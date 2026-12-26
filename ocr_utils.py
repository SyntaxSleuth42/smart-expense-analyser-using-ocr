import re
from collections import Counter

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
    candidates = []
    for line in lines[:8]:
        low = line.lower()
        if len(line) < 3 or low in ignored:
            continue
        if re.search(r"gstin|invoice\s*(no|number)|phone|tel|www\.|@", low):
            continue
        letters = sum(c.isalpha() for c in line)
        if letters >= 3:
            candidates.append(line)
    return candidates[0] if candidates else "Unknown Merchant"


def extract_date(text):
    patterns = [
        r"\b(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})\b",
        r"\b(\d{1,2}\.\d{1,2}\.\d{2,4})\b",
        r"\b(\d{4}[/-]\d{1,2}[/-]\d{1,2})\b",
    ]
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return match.group(1)
    return ""


def _money_matches(text):
    return [float(x.replace(",", "")) for x in re.findall(r"(?<!\d)(?:₹|Rs\.?|INR\s*)?\s*(\d{1,7}(?:,\d{3})*(?:\.\d{1,2})?)", text, flags=re.I)]


def extract_total(lines):
    priority = ["grand total", "net total", "amount payable", "amount due", "total", "bill amount", "payable"]
    for line in reversed(lines):
        low = line.lower()
        if any(key in low for key in priority):
            values = _money_matches(line)
            if values:
                return values[-1]
    values = _money_matches("\n".join(lines))
    return max(values) if values else 0.0


def extract_tax(lines):
    for line in lines:
        low = line.lower()
        if "gst" in low or "tax" in low:
            values = _money_matches(line)
            if values:
                return values[-1]
    return 0.0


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


def extract_items(lines, total):
    items = []
    skip_words = ["subtotal", "total", "gst", "tax", "invoice", "date", "cash", "change", "discount", "phone", "address"]
    money_pattern = re.compile(r"(.+?)\s+(?:x\s*)?(\d+(?:\.\d+)?)\s*$")
    for line in lines:
        low = line.lower()
        if any(word in low for word in skip_words):
            continue
        matches = re.findall(r"(\d{1,7}(?:,\d{3})*(?:\.\d{1,2})?)", line)
        if not matches:
            continue
        if len(line) < 4:
            continue
        price = float(matches[-1].replace(",", ""))
        name = re.sub(r"(?:₹|rs\.?|inr)?\s*\d{1,7}(?:,\d{3})*(?:\.\d{1,2})?\s*$", "", line, flags=re.I).strip(" -:")
        if len(name) < 2 or len(name) > 60:
            continue
        if not any(c.isalpha() for c in name):
            continue
        quantity = 1
        q_match = re.search(r"\b(?:x|qty)\s*(\d+(?:\.\d+)?)\b", line, flags=re.I)
        if q_match:
            quantity = float(q_match.group(1))
        items.append({"item_name": name, "quantity": quantity, "price": price})
        if len(items) >= 15:
            break
    return items


def categorize(text):
    low = text.lower()
    scores = Counter()
    for category, keywords in CATEGORIES.items():
        for keyword in keywords:
            if keyword in low:
                scores[category] += 1
    return scores.most_common(1)[0][0] if scores else "Other"


def process_text(text):
    lines = [_clean_line(line) for line in text.splitlines() if _clean_line(line)]
    total = extract_total(lines)
    tax = extract_tax(lines)
    subtotal = extract_subtotal(lines, total, tax)
    return {
        "merchant_name": extract_merchant(lines),
        "expense_date": extract_date(text),
        "category": categorize(text),
        "subtotal": subtotal,
        "tax": tax,
        "total_amount": total,
        "items": extract_items(lines, total),
        "raw_text": text,
    }
