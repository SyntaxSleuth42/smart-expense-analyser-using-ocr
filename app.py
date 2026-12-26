import csv
import io
import os
import sqlite3
from datetime import datetime, timedelta

from flask import Flask, flash, jsonify, redirect, render_template, request, send_file, url_for
from werkzeug.utils import secure_filename

from ocr_utils import process_text

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
# Postgres when a connection string is set (Vercel), SQLite on your own computer.
DATABASE_URL = os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_URL")
DB_PATH = os.path.join(BASE_DIR, "instance", "expenses.db")

if not DATABASE_URL:
    if os.environ.get("VERCEL"):
        raise RuntimeError("DATABASE_URL is not set. Connect a Postgres database in Vercel, then redeploy.")
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)

# Vercel serves public/ from its CDN; static_folder makes the same URLs work locally.
app = Flask(__name__, static_folder="public", static_url_path="")
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-this-secret-key")
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024


class Database:
    """Small wrapper so the same queries run on SQLite and Postgres."""

    def __init__(self):
        if DATABASE_URL:
            import psycopg
            from psycopg.rows import dict_row

            self.conn = psycopg.connect(DATABASE_URL, row_factory=dict_row, prepare_threshold=None)
        else:
            self.conn = sqlite3.connect(DB_PATH)
            self.conn.row_factory = sqlite3.Row

    def execute(self, sql, params=()):
        if DATABASE_URL:
            sql = sql.replace("?", "%s")
        return self.conn.execute(sql, params)

    def commit(self):
        self.conn.commit()

    def close(self):
        self.conn.close()


def get_db():
    return Database()


def init_db():
    id_type = "SERIAL PRIMARY KEY" if DATABASE_URL else "INTEGER PRIMARY KEY AUTOINCREMENT"
    conn = get_db()
    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS expenses (
            expense_id {id_type},
            merchant_name TEXT,
            address TEXT DEFAULT '',
            expense_date TEXT,
            category TEXT,
            subtotal DOUBLE PRECISION DEFAULT 0,
            tax DOUBLE PRECISION DEFAULT 0,
            total_amount DOUBLE PRECISION DEFAULT 0,
            receipt_image TEXT,
            raw_text TEXT,
            created_at TEXT NOT NULL
        )""")
    # Migrate older databases without leaving a failed PostgreSQL
    # transaction behind. New databases already get the column above.
    if DATABASE_URL:
        conn.execute("ALTER TABLE expenses ADD COLUMN IF NOT EXISTS address TEXT DEFAULT ''")
    else:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(expenses)").fetchall()}
        if "address" not in columns:
            conn.execute("ALTER TABLE expenses ADD COLUMN address TEXT DEFAULT ''")

    conn.execute("""
        CREATE TABLE IF NOT EXISTS app_settings (
            setting_key TEXT PRIMARY KEY,
            setting_value TEXT NOT NULL
        )""")
    budget_row = conn.execute(
        "SELECT setting_value FROM app_settings WHERE setting_key = ?",
        ("monthly_budget",),
    ).fetchone()
    if not budget_row:
        conn.execute(
            "INSERT INTO app_settings (setting_key, setting_value) VALUES (?, ?)",
            ("monthly_budget", "20000"),
        )

    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS expense_items (
            item_id {id_type},
            expense_id INTEGER NOT NULL REFERENCES expenses(expense_id) ON DELETE CASCADE,
            item_name TEXT,
            quantity DOUBLE PRECISION DEFAULT 1,
            price DOUBLE PRECISION DEFAULT 0
        )""")
    conn.commit()
    conn.close()


def to_float(value, default=0.0):
    try:
        cleaned = str(value).replace(",", "").replace("₹", "").strip()
        return float(cleaned) if cleaned else default
    except (ValueError, TypeError):
        return default


def normalize_date(value):
    value = (value or "").strip()
    if not value:
        return ""
    formats = ["%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y-%m-%d", "%d/%m/%y", "%d-%m-%y"]
    for fmt in formats:
        try:
            return datetime.strptime(value, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return value


@app.context_processor
def inject_globals():
    return {"categories": ["Food", "Groceries", "Shopping", "Travel", "Healthcare", "Bills", "Entertainment", "Other"]}


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/scan", methods=["POST"])
def scan():
    # The browser does the OCR (Tesseract.js) and sends only the text.
    text = request.form.get("raw_text", "").strip()
    if not text:
        flash("No text could be read from that image. Try a clearer photo.", "error")
        return redirect(url_for("index"))

    extracted = process_text(text)
    extracted["expense_date"] = normalize_date(extracted.get("expense_date", ""))
    extracted["receipt_image"] = request.form.get("receipt_name", "")
    return render_template("review.html", data=extracted)


@app.route("/save", methods=["POST"])
def save_expense():
    merchant = request.form.get("merchant_name", "").strip() or "Unknown Merchant"
    expense_date = normalize_date(request.form.get("expense_date", ""))
    category = request.form.get("category", "Other").strip() or "Other"
    address = request.form.get("address", "").strip()
    subtotal = to_float(request.form.get("subtotal"))
    tax = to_float(request.form.get("tax"))
    total = to_float(request.form.get("total_amount"))
    raw_text = request.form.get("raw_text", "")
    receipt_image = request.form.get("receipt_image", "")

    if total == 0 and subtotal > 0:
        total = subtotal + tax

    conn = get_db()
    cur = conn.execute(
        """INSERT INTO expenses
           (merchant_name, address, expense_date, category, subtotal, tax, total_amount, receipt_image, raw_text, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING expense_id""",
        (merchant, address, expense_date, category, subtotal, tax, total, receipt_image, raw_text, datetime.now().isoformat(timespec="seconds")),
    )
    expense_id = cur.fetchone()["expense_id"]

    item_names = request.form.getlist("item_name[]")
    quantities = request.form.getlist("quantity[]")
    prices = request.form.getlist("price[]")
    for i, name in enumerate(item_names):
        name = name.strip()
        if not name:
            continue
        quantity = to_float(quantities[i] if i < len(quantities) else 1, 1)
        price = to_float(prices[i] if i < len(prices) else 0)
        conn.execute(
            "INSERT INTO expense_items (expense_id, item_name, quantity, price) VALUES (?, ?, ?, ?)",
            (expense_id, name, quantity, price),
        )

    conn.commit()
    conn.close()
    flash("Expense saved successfully.", "success")
    return redirect(url_for("dashboard"))


@app.route("/dashboard")
def dashboard():
    conn = get_db()

    summary = conn.execute(
        """SELECT COUNT(*) AS count, COALESCE(SUM(total_amount),0) AS total,
                  COALESCE(AVG(total_amount),0) AS average FROM expenses"""
    ).fetchone()

    category_rows = conn.execute(
        """SELECT category, COALESCE(SUM(total_amount),0) AS total
           FROM expenses GROUP BY category ORDER BY total DESC"""
    ).fetchall()

    month_rows = conn.execute(
        """SELECT substr(expense_date,1,7) AS month, COALESCE(SUM(total_amount),0) AS total
           FROM expenses WHERE expense_date != '' GROUP BY month ORDER BY month"""
    ).fetchall()

    recent = conn.execute(
        """SELECT * FROM expenses ORDER BY expense_id DESC LIMIT 8"""
    ).fetchall()

    top_expenses = conn.execute(
        """SELECT * FROM expenses ORDER BY total_amount DESC LIMIT 5"""
    ).fetchall()

    top_items = conn.execute(
        """SELECT item_name,
                  COALESCE(SUM(quantity),0) AS quantity,
                  COALESCE(SUM(quantity * price),0) AS spending
           FROM expense_items
           WHERE item_name != ''
           GROUP BY item_name
           ORDER BY spending DESC
           LIMIT 5"""
    ).fetchall()

    today = datetime.now().date()
    current_month = today.strftime("%Y-%m")
    previous_month = (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")

    current_month_spending = conn.execute(
        """SELECT COALESCE(SUM(total_amount),0) AS total
           FROM expenses WHERE substr(expense_date,1,7) = ?""",
        (current_month,),
    ).fetchone()["total"]

    previous_month_spending = conn.execute(
        """SELECT COALESCE(SUM(total_amount),0) AS total
           FROM expenses WHERE substr(expense_date,1,7) = ?""",
        (previous_month,),
    ).fetchone()["total"]

    budget_row = conn.execute(
        "SELECT setting_value FROM app_settings WHERE setting_key = ?",
        ("monthly_budget",),
    ).fetchone()
    monthly_budget = to_float(budget_row["setting_value"], 20000) if budget_row else 20000
    budget_used_pct = (current_month_spending / monthly_budget * 100) if monthly_budget > 0 else 0
    budget_remaining = max(monthly_budget - current_month_spending, 0)

    insights = []
    category_data = [dict(row) for row in category_rows]
    total_spending = float(summary["total"] or 0)

    if category_data and total_spending > 0:
        top_category = category_data[0]
        share = float(top_category["total"]) / total_spending * 100
        insights.append(
            f"{top_category['category']} is your highest spending category at "
            f"₹{float(top_category['total']):,.2f} ({share:.1f}% of total spending)."
        )

    if previous_month_spending > 0:
        change = ((current_month_spending - previous_month_spending) / previous_month_spending) * 100
        direction = "increased" if change >= 0 else "decreased"
        insights.append(
            f"Your spending {direction} by {abs(change):.1f}% compared with {previous_month}."
        )
    elif current_month_spending > 0:
        insights.append(
            f"You have recorded ₹{float(current_month_spending):,.2f} in spending for {current_month}."
        )

    if monthly_budget > 0 and current_month_spending > monthly_budget:
        insights.append(
            f"You are ₹{float(current_month_spending - monthly_budget):,.2f} over your monthly budget."
        )
    elif monthly_budget > 0:
        insights.append(
            f"You have ₹{float(budget_remaining):,.2f} remaining from your monthly budget."
        )

    all_expenses = conn.execute(
        "SELECT expense_id, merchant_name, category, total_amount FROM expenses"
    ).fetchall()

    category_stats = {}
    for row in all_expenses:
        cat = row["category"] or "Other"
        category_stats.setdefault(cat, []).append(float(row["total_amount"] or 0))

    unusual = []
    overall_average = float(summary["average"] or 0)
    for row in all_expenses:
        amount = float(row["total_amount"] or 0)
        values = category_stats.get(row["category"] or "Other", [])
        cat_average = sum(values) / len(values) if values else 0
        threshold = max(cat_average * 1.75, overall_average * 1.5, 1000)
        if amount >= threshold:
            unusual.append({
                "merchant_name": row["merchant_name"],
                "category": row["category"],
                "total_amount": amount,
                "reason": f"₹{amount:,.2f} is unusually high for this spending pattern."
            })
    unusual.sort(key=lambda x: x["total_amount"], reverse=True)
    unusual = unusual[:3]

    conn.close()

    return render_template(
        "dashboard.html",
        summary=summary,
        category_rows=category_rows,
        month_rows=month_rows,
        recent=recent,
        top_expenses=top_expenses,
        top_items=top_items,
        insights=insights[:4],
        unusual=unusual,
        current_month=current_month,
        current_month_spending=current_month_spending,
        previous_month_spending=previous_month_spending,
        monthly_budget=monthly_budget,
        budget_used_pct=min(budget_used_pct, 100),
        budget_remaining=budget_remaining,
    )


@app.route("/budget", methods=["POST"])
def update_budget():
    budget = to_float(request.form.get("monthly_budget"), 20000)
    if budget <= 0:
        flash("Budget must be greater than zero.", "error")
        return redirect(url_for("dashboard"))

    conn = get_db()
    existing = conn.execute(
        "SELECT setting_value FROM app_settings WHERE setting_key = ?",
        ("monthly_budget",),
    ).fetchone()
    if existing:
        conn.execute(
            "UPDATE app_settings SET setting_value = ? WHERE setting_key = ?",
            (str(budget), "monthly_budget"),
        )
    else:
        conn.execute(
            "INSERT INTO app_settings (setting_key, setting_value) VALUES (?, ?)",
            ("monthly_budget", str(budget)),
        )
    conn.commit()
    conn.close()
    flash("Monthly budget updated.", "success")
    return redirect(url_for("dashboard"))


@app.route("/history")
def history():
    conn = get_db()
    expenses = conn.execute("SELECT * FROM expenses ORDER BY expense_id DESC").fetchall()
    conn.close()
    return render_template("history.html", expenses=expenses)


@app.route("/expense/<int:expense_id>")
def expense_detail(expense_id):
    conn = get_db()
    expense = conn.execute("SELECT * FROM expenses WHERE expense_id = ?", (expense_id,)).fetchone()
    items = conn.execute("SELECT * FROM expense_items WHERE expense_id = ?", (expense_id,)).fetchall()
    conn.close()
    if not expense:
        flash("Expense not found.", "error")
        return redirect(url_for("history"))
    return render_template("expense_detail.html", expense=expense, items=items)


@app.route("/expense/<int:expense_id>/delete", methods=["POST"])
def delete_expense(expense_id):
    conn = get_db()
    conn.execute("DELETE FROM expense_items WHERE expense_id = ?", (expense_id,))
    conn.execute("DELETE FROM expenses WHERE expense_id = ?", (expense_id,))
    conn.commit()
    conn.close()
    flash("Expense deleted.", "success")
    return redirect(url_for("history"))


@app.route("/api/dashboard")
def dashboard_api():
    conn = get_db()
    categories = [dict(row) for row in conn.execute("SELECT category, SUM(total_amount) AS total FROM expenses GROUP BY category ORDER BY total DESC")]
    months = [dict(row) for row in conn.execute("SELECT substr(expense_date,1,7) AS month, SUM(total_amount) AS total FROM expenses WHERE expense_date != '' GROUP BY month ORDER BY month")]
    budget_row = conn.execute("SELECT setting_value FROM app_settings WHERE setting_key = ?", ("monthly_budget",)).fetchone()
    budget = to_float(budget_row["setting_value"], 20000) if budget_row else 20000
    conn.close()
    return jsonify({"categories": categories, "months": months, "monthly_budget": budget})


@app.route("/export/csv")
def export_csv():
    conn = get_db()
    rows = conn.execute("SELECT * FROM expenses ORDER BY expense_id DESC").fetchall()
    conn.close()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Expense ID", "Merchant", "Address", "Date", "Category", "Subtotal", "Tax", "Total", "Created At"])
    for row in rows:
        writer.writerow([row["expense_id"], row["merchant_name"], row["address"], row["expense_date"], row["category"], row["subtotal"], row["tax"], row["total_amount"], row["created_at"]])

    data = io.BytesIO(output.getvalue().encode("utf-8"))
    return send_file(data, mimetype="text/csv", as_attachment=True, download_name="expense_history.csv")


@app.errorhandler(413)
def too_large(_error):
    flash("The submitted text is too large.", "error")
    return redirect(url_for("index"))


init_db()

if __name__ == "__main__":
    app.run(debug=True)
