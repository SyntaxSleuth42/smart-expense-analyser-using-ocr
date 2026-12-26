import re
from collections import Counter

from ml_classifier import MODEL

CATEGORIES = {
    "Food": ["restaurant", "cafe", "coffee", "pizza", "burger", "food", "bakery", "hotel", "swiggy", "zomato", "domino", "kfc", "mcdonald"],
    "Groceries": ["grocery", "supermarket", "mart", "vegetable", "fruit", "milk", "rice", "flour", "bigbasket", "blinkit", "dmart", "reliance fresh"],
    "Shopping": ["mall", "fashion", "clothing", "shirt", "shoe", "amazon", "flipkart", "myntra", "store", "retail"],
    "Travel": ["uber", "ola", "rapido", "fuel", "petrol", "diesel", "metro", "railway", "flight", "airlines", "bus", "taxi", "parking"],
    "Healthcare": ["pharmacy", "medical", "medicine", "hospital", "clinic", "apollo", "diagnostic", "health"],
    "Bills": ["electricity", "water bill", "gas", "internet", "broadband", "mobile recharge", "jio", "airtel", "vi", "bill"],
    "Entertainment": ["movie", "cinema", "netflix", "spotify", "game", "theatre", "entertainment"],
}


def _clean_line(line):
    return re.sub(r"\s+", " ", line).strip()


def extract_merchant(lines):
    ignored = {"invoice", "receipt", "tax invoice", "cash memo", "bill", "order"}
    for line in lines[:10]:
        low = line.lower()
        if len(line) < 3 or low in ignored:
            continue
        if re.search(r"gstin|invoice\s*(no|number)|phone|ph\.?\s*no|tel|www\.|@", low):
            continue
        # Address lines often contain sector/road/plot/floor or a PIN code.
        if re.search(r"\b(?:sector|plot|floor|phase|nagar|colony)\b", low) or re.search(r"\b\d{5,6}\b", line):
            continue
        if sum(c.isalpha() for c in line) >= 3:
            return line
    return "Unknown Merchant"


def extract_address(lines):
    address_parts = []
    started = False
    for line in lines[:12]:
        low = line.lower()
        if not started:
            if re.search(r"\b(?:sector|plot|floor|phase|nagar|colony|road|street)\b", low) or re.search(r"\b\d{5,6}\b", line):
                started = True
            else:
                continue

        if re.search(r"gstin|invoice\s*(no|number)|invoice\s*date|ph\.?\s*no|phone|tel|^item\b", low):
            break

        address_parts.append(line)
        # Receipt address blocks are normally only a few lines.
        if len(address_parts) >= 3:
            break

    return ", ".join(address_parts)


def extract_date(text):
    patterns = [
        r"\b(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})\b",
        r"\b(\d{1,2}\.\d{1,2}\.\d{2,4})\b",
        r"\b(\d{4}[/-]\d{1,2}[/-]\d{1,2})\b",
        r"\b(\d{1,2}[-/ ](?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[-/ ]\d{2,4})\b",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.I)
        if match:
            return match.group(1)
    return ""


def _money_matches(text):
    return [float(x.replace(",", "")) for x in re.findall(r"(?<!\d)(?:₹|Rs\.?|INR\s*)?\s*(\d{1,7}(?:,\d{3})*(?:\.\d{1,2})?)", text, flags=re.I)]


def extract_total(lines):
    priority = ["grand total", "net total", "amount payable", "amount due", "total", "bill amount", "payable"]
    for line in reversed(lines):
        low = line.lower()
        if "total qty" in low or "total quantity" in low:
            continue
        if any(key in low for key in priority):
            values = _money_matches(line)
            if values:
                return values[-1]
    values = _money_matches("\n".join(lines))
    return max(values) if values else 0.0


def extract_tax(lines):
    tax_values = []
    for line in lines:
        low = line.lower()
        if re.search(r"\b(?:cgst|sgst|igst|tax|s\.tax)\b", low):
            values = _money_matches(line)
            if values:
                tax_values.append(values[-1])
    return round(sum(tax_values), 2)


def extract_subtotal(lines, total, tax):
    for line in lines:
        low = line.lower()
        if "subtotal" in low or "sub total" in low:
            values = _money_matches(line)
            if values:
                return values[-1]
    if total and tax:
        return max(total - tax, 0)
    return total


def _parse_item_line(line):
    # Typical row: item name + qty + rate + total.
    match = re.search(
        r"^(.*?)\s+(\d+(?:\.\d+)?)\s+(\d{1,7}(?:,\d{3})*(?:\.\d{1,2})?)\s+(\d{1,7}(?:,\d{3})*(?:\.\d{1,2})?)\s*$",
        line,
    )
    if match:
        name, qty, rate, line_total = match.groups()
        return {
            "item_name": name.strip(" -:|"),
            "quantity": float(qty),
            "price": float(rate.replace(",", "")),
            "line_total": float(line_total.replace(",", "")),
        }

    # Fallback: item name + qty + rate.
    match = re.search(
        r"^(.*?)\s+(\d+(?:\.\d+)?)\s+(\d{1,7}(?:,\d{3})*(?:\.\d{1,2})?)\s*$",
        line,
    )
    if match:
        name, qty, rate = match.groups()
        return {
            "item_name": name.strip(" -:|"),
            "quantity": float(qty),
            "price": float(rate.replace(",", "")),
            "line_total": None,
        }
    return None


def extract_items(lines, total):
    # Only parse rows inside the receipt's Item/Qty/Rate/Total table.
    header_index = None
    for i, line in enumerate(lines):
        low = line.lower()
        if re.search(r"\bitem\b", low) and re.search(r"\bqty\b|\bquantity\b", low) and re.search(r"\brate\b|\bprice\b", low):
            header_index = i
            break

    if header_index is None:
        return []

    stop_words = ("total qty", "subtotal", "sub total", "cgst", "sgst", "igst", "s.tax", "grand total", "total:", "amount payable")
    table_lines = []
    for line in lines[header_index + 1:]:
        low = line.lower()
        if any(word in low for word in stop_words):
            break
        if line:
            table_lines.append(line)

    logical_rows = []
    pending = ""
    for line in table_lines:
        parsed = _parse_item_line(line)

        if parsed:
            if pending:
                parsed["item_name"] = f"{pending} {parsed['item_name']}".strip()
                pending = ""
            logical_rows.append(parsed)
            continue

        # Standalone line without prices: usually a wrapped product name.
        if re.search(r"\d", line):
            # If OCR separated a numeric suffix from a wrapped name, preserve the text
            # but do not reinterpret unrelated header numbers as an item.
            fragment = re.sub(r"\s+\d+(?:\.\d+)?\s*$", "", line).strip()
            if fragment:
                if logical_rows:
                    logical_rows[-1]["item_name"] = f"{logical_rows[-1]['item_name']} {fragment}".strip()
                else:
                    pending = f"{pending} {fragment}".strip()
        elif len(line) >= 2:
            letters = [c for c in line if c.isalpha()]
            is_upper_fragment = bool(letters) and all(c.isupper() for c in letters)
            if is_upper_fragment:
                pending = f"{pending} {line}".strip()
            elif logical_rows:
                logical_rows[-1]["item_name"] = f"{logical_rows[-1]['item_name']} {line}".strip()
            else:
                pending = f"{pending} {line}".strip()

    cleaned = []
    for item in logical_rows:
        name = re.sub(r"\s+", " ", item["item_name"]).strip()
        if len(name) < 2 or not any(c.isalpha() for c in name):
            continue
        item["item_name"] = name
        cleaned.append(item)
        if len(cleaned) >= 30:
            break
    return cleaned


def categorize_rules(text):
    low = text.lower()
    scores = Counter()
    for category, keywords in CATEGORIES.items():
        for keyword in keywords:
            if keyword in low:
                scores[category] += 1
    return scores.most_common(1)[0][0] if scores else "Other"


def categorize(text):
    # ML prediction is primary; rules provide a conservative fallback
    # for very low-confidence OCR text.
    ml_category, confidence = MODEL.predict(text)
    if confidence >= 0.38:
        return ml_category, confidence, "Machine Learning (Naive Bayes)"

    rule_category = categorize_rules(text)
    if rule_category != "Other":
        return rule_category, confidence, "Rule-based fallback"

    return ml_category, confidence, "Machine Learning (low confidence)"


def process_text(text):
    lines = [_clean_line(line) for line in text.splitlines() if _clean_line(line)]
    total = extract_total(lines)
    tax = extract_tax(lines)
    subtotal = extract_subtotal(lines, total, tax)
    category, category_confidence, category_method = categorize(text)
    return {
        "merchant_name": extract_merchant(lines),
        "address": extract_address(lines),
        "expense_date": extract_date(text),
        "category": category,
        "category_confidence": category_confidence,
        "category_method": category_method,
        "subtotal": subtotal,
        "tax": tax,
        "total_amount": total,
        "items": extract_items(lines, total),
        "raw_text": text,
    }
