import re
import csv
import io
from datetime import datetime

# Category Mapping Rules
CATEGORY_RULES = {
    "Food": ["swiggy", "zomato", "restaurant", "cafe", "hotel", "food", "eat", "dining"],
    "Travel": ["uber", "ola", "rapido", "bus", "petrol", "train", "metro", "fuel", "irctc"],
    "Shopping": ["amazon", "flipkart", "myntra", "ajio", "meesho", "shopping", "mart"],
    "Entertainment": ["netflix", "spotify", "youtube", "hotstar", "prime", "movie"],
    "Utilities": ["airtel", "jio", "recharge", "electricity", "eb", "bill", "broadband"],
    "Salary": ["salary", "payroll", "company credit", "wages"],
    "Investment": ["groww", "zerodha", "mutual fund", "sip", "investment", "stock"],
}

NOTE_GENERATION_RULES = {
    "swiggy": "Food / Dinner",
    "zomato": "Food / Meal",
    "uber": "Travel / Commute",
    "ola": "Travel / Commute",
    "netflix": "Monthly Subscription",
    "spotify": "Music Subscription",
    "airtel": "Mobile Recharge",
    "jio": "Mobile Recharge",
    "amazon": "Online Shopping",
}

INVALID_KEYWORDS = [
    "transaction statement", "statement period", "total", "sent ₹", 
    "received ₹", "balance", "header text", "empty rows", 
    "metadata", "summary rows", "opening balance", "closing balance"
]

def clean_amount(amount_str):
    if not amount_str:
        return 0.0
    # Remove ₹ symbol, commas, and other non-numeric chars except period
    cleaned = re.sub(r'[^\d.]', '', str(amount_str))
    try:
        return float(cleaned)
    except ValueError:
        return 0.0

def parse_date(date_str):
    if not date_str:
        return datetime.now().strftime("%Y-%m-%d")
    
    # Try various formats
    formats = ["%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y", "%d %b, %Y"]
    for fmt in formats:
        try:
            return datetime.strptime(date_str.strip(), fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return datetime.now().strftime("%Y-%m-%d")

def extract_merchant_and_type(description):
    desc_lower = description.lower()
    
    # Type Detection
    tx_type = "expense"
    if any(k in desc_lower for k in ["credited", "received", "salary", "income"]):
        tx_type = "income"
    elif any(k in desc_lower for k in ["debited", "paid", "sent", "purchase"]):
        tx_type = "expense"
    
    # Name Extraction
    name = description
    name_match = re.search(r'(?:Paid to|Received from|Debited to|Credited to)\s+(.*?)(?:\s+UPI|$)', description, re.I)
    if name_match:
        name = name_match.group(1).strip()
    
    # Further cleanup for common patterns
    name = re.sub(r'UPI Transaction ID:.*', '', name, flags=re.I).strip()
    name = re.sub(r'UTR:.*', '', name, flags=re.I).strip()
    
    return name, tx_type

def detect_category(name, tx_type):
    name_lower = name.lower()
    if tx_type == "income":
        if "salary" in name_lower or "payroll" in name_lower:
            return "Salary"
        return "Income"
    
    for category, keywords in CATEGORY_RULES.items():
        if any(k in name_lower for k in keywords):
            return category
    return "Miscellaneous"

def generate_note(name):
    name_lower = name.lower()
    for key, note in NOTE_GENERATION_RULES.items():
        if key in name_lower:
            return note
    return f"Payment for {name}"

class TransactionParser:
    @staticmethod
    def parse_csv(file_bytes):
        decoded = file_bytes.decode('utf-8-sig', errors='ignore')
        reader = csv.DictReader(io.StringIO(decoded))
        
        raw_transactions = []
        seen_keys = set()
        
        for row in reader:
            # 1. Ignore Invalid Rows
            row_content = " ".join(str(v) for v in row.values()).lower()
            if any(k in row_content for k in INVALID_KEYWORDS):
                continue
            
            # Extract basic info (handling different CSV column names)
            date_raw = row.get('Date') or row.get('date') or row.get('Transaction Date')
            desc_raw = row.get('Description') or row.get('description') or row.get('Details') or row.get('Narration')
            amount_raw = row.get('Amount') or row.get('amount') or row.get('Transaction Amount')
            
            if not desc_raw or not amount_raw:
                continue
            
            # 2. Extract Clean Fields
            name, tx_type = extract_merchant_and_type(desc_raw)
            amount = clean_amount(amount_raw)
            date = parse_date(date_raw)
            
            if amount <= 0:
                continue
                
            # 3. Duplicate Filtering (date + amount + merchant)
            key = (date, amount, name.lower(), tx_type)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            
            # 4. Category and Note
            category = detect_category(name, tx_type)
            note = generate_note(name)
            
            raw_transactions.append({
                "date": date,
                "category": category,
                "name": name,
                "note": note,
                "type": tx_type,
                "amount": amount
            })
            
        return raw_transactions
