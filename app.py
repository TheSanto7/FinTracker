from __future__ import annotations

import csv
import io
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from flask import Flask, jsonify, request
from dotenv import load_dotenv

from database import (
    DEFAULT_CATEGORIES,
    RepositoryConflictError,
    create_repository,
    ensure_mysql_database,
)

try:
    import fitz  # type: ignore
except ImportError:  # pragma: no cover
    fitz = None

try:
    import pdfplumber  # type: ignore
except ImportError:  # pragma: no cover
    pdfplumber = None

try:
    from flask_cors import CORS
except ImportError:  # pragma: no cover
    CORS = None


APP_DIR = Path(__file__).resolve().parent
load_dotenv(APP_DIR / ".env")
import json

repository = create_repository(APP_DIR)

EXPENSE_CATEGORY_RULES = {
    "Food": [
        "zomato", "swiggy", "restaurant", "cafe",
        "food", "coffee", "tea",
        "vasantha bhavan", "bhavan"
    ],

    "Travel": [
        "uber", "ola", "rapido", "metro",
        "petrol", "fuel", "bus", "train",
        "transport"
    ],

    "Shopping": [
        "amazon", "flipkart", "myntra",
        "store", "shopping",
        "super market", "maligai"
    ],

    "Healthcare": [
        "hospital", "clinic", "doctor",
        "pharmacy", "medical"
    ],

    "Entertainment": [
        "netflix", "spotify", "movie",
        "cinema", "game"
    ],

    "Utilities": [
        "electricity", "water", "wifi",
        "internet", "mobile", "recharge"
    ],

    "Education": [
        "college", "school", "course",
        "book", "fees"
    ],

    "Investment": [
        "groww", "zerodha", "mutual",
        "stock", "sip",
        "auragold", "angel one "
    ],
}


INCOME_CATEGORY_RULES = {
    "Salary": [
        "salary", "payroll"
    ],

    "Freelance": [
        "freelance", "project", "client"
    ],

    "Investment": [
        "dividend", "interest", "investment",
        "auragold", "angleone"
    ],

    "Gift": [
        "gift", "cashback", "reward", "refund"
    ],
}

CSV_HEADER_ALIASES = {
    "date": ["date", "transaction date", "transaction_date", "txn date", "value date"],
    "name": ["name", "merchant", "payee", "party", "beneficiary"],
    "description": ["description", "details", "remarks", "narration", "particulars", "transaction details"],
    "type": ["type", "transaction type", "dr/cr", "direction"],
    "amount": ["amount", "transaction amount"],
    "debit": ["debit", "withdrawal", "paid out", "dr"],
    "credit": ["credit", "deposit", "received", "cr"],
    "user_note": ["user notes", "notes", "note", "memo"],
}

MONEY_PATTERN = r"(?:Rs\.?|INR|₹|â‚¹|\?)\s*(?P<amount>[0-9,]+(?:\.\d{1,2})?)"
GPAY_PATTERN = re.compile(
    r"(?:(?P<date>\d{1,2}\s+[A-Za-z]{3},?\s+\d{4})\s+)?"
    r"(?P<verb>Paid to|Received from|Debited to|Credited to|Credited by|Paid|Received|Debited|Credited)\s+"
    r"(?P<name>.*?)\s*"
    + MONEY_PATTERN,
    re.IGNORECASE,
)

BANK_LINE_PATTERN = re.compile(
    r"^(?P<date>\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2})\s+"
    r"(?P<name>.+?)\s+"
    r"(?P<amount>[0-9,]+(?:\.\d{1,2})?)\s*"
    r"(?P<type>debit|credit|paid|received|expense|income)?$",
    re.IGNORECASE,
)

GPAY_BLOCK_DATE_PATTERN = re.compile(r"^\d{1,2}\s+[A-Za-z]{3},?\s+\d{4}$", re.IGNORECASE)
GPAY_BLOCK_PATTERN = re.compile(
    r"(?P<verb>Received from|Credited by|Credited to|Paid to|Debited to)\s+"
    r"(?P<name>.+?)(?:\s+UPI Transaction ID:|\s+UTR:|\s+Bank ref no:|$)",
    re.IGNORECASE,
)
GPAY_BLOCK_STOP_PREFIXES = ("page ", "transaction statement")


def normalize_whitespace(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def clean_money(value: Any) -> float:
    return abs(parse_signed_money(value))


def parse_signed_money(value: Any) -> float:
    if value is None:
        return 0.0
    raw_value = normalize_whitespace(str(value))
    negative = raw_value.startswith("(") and raw_value.endswith(")")
    raw = re.sub(r"[^0-9.\-]", "", raw_value)
    if not raw or raw in {".", "-", "-."}:
        return 0.0
    amount = float(raw)
    if negative and amount > 0:
        amount *= -1
    return amount


def infer_transaction_type(*parts: str, fallback: str = "expense") -> str:
    joined = " ".join(parts).lower()
    if any(token in joined for token in ("received", "credited", "credit", "income", "salary", "refund")):
        return "income"
    if any(token in joined for token in ("paid", "debited", "debit", "expense", "purchase", "bill")):
        return "expense"
    return fallback


def detect_category(name: str, tx_type: str, description: str = "") -> str:
    haystack = f"{name} {description}".lower()
    if tx_type == "income":
        for category, keywords in INCOME_CATEGORY_RULES.items():
            if any(keyword in haystack for keyword in keywords):
                return category
        return "Income"

    for category, keywords in EXPENSE_CATEGORY_RULES.items():
        if any(keyword in haystack for keyword in keywords):
            return category
    return "Miscellaneous"

def generate_note(category: str) -> str:
    notes_map = {
        "Food": "Dining",
        "Travel": "Transport",
        "Shopping": "Shopping",
        "Healthcare": "Medical",
        "Entertainment": "Entertainment",
        "Utilities": "Bills",
        "Education": "Education",
        "Investment": "Investment",
        "Salary": "Salary",
        "Freelance": "Freelance",
        "Gift": "Gift",
    }

    return notes_map.get(category, "")
def parse_display_date(raw: str | None) -> str:
    if not raw:
        return datetime.today().strftime("%Y-%m-%d")

    value = normalize_whitespace(raw).replace(".", "/")
    formats = (
        "%Y-%m-%d",
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%d/%m/%y",
        "%d-%m-%y",
        "%d %b, %Y",
        "%d %b %Y",
        "%d %B, %Y",
        "%d %B %Y",
        "%b %d, %Y",
        "%B %d, %Y",
    )
    for fmt in formats:
        try:
            return datetime.strptime(value, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue

    try:
        return datetime.fromisoformat(value).strftime("%Y-%m-%d")
    except ValueError:
        return datetime.today().strftime("%Y-%m-%d")


def build_transaction_payload(source: dict[str, Any]) -> dict[str, Any]:
    tx_type = str(source.get("type", "expense")).lower()

    if tx_type not in {"income", "expense"}:
        tx_type = infer_transaction_type(
            source.get("name", ""),
            source.get("user_note", ""),
            source.get("raw_text", "")
        )

    name = normalize_whitespace(str(source.get("name", "")))

    note_source = (
        source["user_note"]
        if "user_note" in source
        else source.get("note", source.get("notes", ""))
    )

    note_value = normalize_whitespace(str(note_source))
    notes_value = normalize_whitespace(
        str(source["notes"] if "notes" in source else "")
    )

    def clean_note(v: Any) -> str:
        raw = normalize_whitespace(str(v) if v is not None else "")
        lowered = raw.lower()

        if not raw or lowered in {"nan", "null", "none", "-"}:
            return ""

        return raw

    user_note = clean_note(note_value)
    notes = clean_note(notes_value)

    explicit_category = normalize_whitespace(
        str(source.get("category", ""))
    )

    if explicit_category:
        category = explicit_category
    else:
        category = detect_category(
            name,
            tx_type,
            user_note or notes or source.get("raw_text", "")
        )

    if not user_note:
        user_note = generate_note(category)

    date = parse_display_date(str(source.get("date", "")))
    amount = clean_money(source.get("amount", 0))

    if not name:
        raise ValueError("Name is required")

    if amount <= 0:
        raise ValueError("Amount must be greater than zero")

    return {
        "date": date,
        "category": category,
        "name": name,
        "user_note": user_note,
        "notes": notes,
        "type": tx_type,
        "amount": amount,
        "raw_text": normalize_whitespace(
            str(source.get("raw_text", ""))
        ),
    }

def resolve_transaction_direction(
    amount_raw: str,
    debit_raw: str,
    credit_raw: str,
    type_raw: str,
    *context_parts: str,
) -> tuple[str, float]:
    credit_amount = clean_money(credit_raw)
    debit_amount = clean_money(debit_raw)

    if credit_amount > 0 and debit_amount == 0:
        return "income", credit_amount
    if debit_amount > 0 and credit_amount == 0:
        return "expense", debit_amount

    inferred_type = infer_transaction_type(type_raw, debit_raw, credit_raw, *context_parts)
    signed_amount = parse_signed_money(amount_raw)
    absolute_amount = abs(signed_amount)

    if type_raw.strip():
        return inferred_type, absolute_amount
    if signed_amount < 0:
        return "expense", absolute_amount
    if signed_amount > 0:
        return "income", absolute_amount
    return inferred_type, clean_money(amount_raw)


def get_alias_value(row: dict[str, Any], aliases: list[str]) -> str:
    normalized = {str(key).strip().lower(): value for key, value in row.items() if key}
    for alias in aliases:
        if alias in normalized and str(normalized[alias]).strip():
            return str(normalized[alias]).strip()
    return ""

def split_merged_pdf_text(text: str) -> list[str]:
    import re

    # normalize spaces
    text = re.sub(r'\s+', ' ', text)

    # split when new date starts
    transactions = re.findall(
        r'\d{1,2}\s+[A-Za-z]{3},?\s+\d{4}.*?(?=\d{1,2}\s+[A-Za-z]{3},?\s+\d{4}|$)',
        text,
        flags=re.IGNORECASE
    )

    return [t.strip() for t in transactions if t.strip()]

def parse_gpay_entry(text: str) -> dict[str, Any] | None:
    match = GPAY_PATTERN.search(text)
    if not match:
        return None

    tx_type = infer_transaction_type(match.group("verb"))
    raw_name = match.group("name")
    name = re.sub(r' UPI.*| Paid.*| Received.*| Credited.*| Debited.*| Bank ref.*| Overseas.*', '', raw_name, flags=re.IGNORECASE).strip()
    name = normalize_whitespace(name)
    amount = clean_money(match.group("amount"))
    if not name or amount <= 0 or len(name.split()) > 10:
        return None

    return {
        "date": parse_display_date(match.group("date")),
        "name": name,
        "user_note": "",
        "type": tx_type,
        "amount": amount,
        "category": detect_category(name, tx_type, text),
        "raw_text": text,
    }


def parse_bank_line(text: str) -> dict[str, Any] | None:
    match = BANK_LINE_PATTERN.search(text)
    if not match:
        return None

    tx_type = infer_transaction_type(match.group("type") or "", match.group("name"))
    raw_name = match.group("name")
    name = re.sub(r' UPI.*| Paid.*| Received.*| Credited.*| Debited.*| Bank ref.*| Overseas.*', '', raw_name, flags=re.IGNORECASE).strip()
    name = normalize_whitespace(name)
    amount = clean_money(match.group("amount"))
    if not name or amount <= 0 or len(name.split()) > 10:
        return None

    return {
        "date": parse_display_date(match.group("date")),
        "name": name,
        "user_note": "",
        "type": tx_type,
        "amount": amount,
        "category": detect_category(name, tx_type, text),
        "raw_text": text,
    }


def parse_gpay_statement_block(date_text: str, block_lines: list[str]) -> dict[str, Any] | None:
    if not block_lines:
        return None

    block_text = normalize_whitespace(" ".join(block_lines))
    match = GPAY_BLOCK_PATTERN.search(block_text)
    if not match:
        return None

    amount_match = re.search(MONEY_PATTERN, block_text, re.IGNORECASE)
    if not amount_match:
        return None

    tx_type = infer_transaction_type(match.group("verb"))
    name = normalize_whitespace(match.group("name"))
    amount = clean_money(amount_match.group("amount"))
    if not name or amount <= 0:
        return None

    return {
        "date": parse_display_date(date_text),
        "name": name,
        "user_note": "",
        "type": tx_type,
        "amount": amount,
        "category": detect_category(name, tx_type, block_text),
        "raw_text": block_text,
    }


def parse_gpay_statement_blocks(text: str) -> list[dict[str, Any]]:
    transactions: list[dict[str, Any]] = []
    lines = [cleaned for cleaned in (normalize_whitespace(line) for line in text.splitlines()) if cleaned]

    index = 0
    while index < len(lines):
        line = lines[index]
        if not GPAY_BLOCK_DATE_PATTERN.match(line):
            index += 1
            continue

        date_text = line
        block_lines: list[str] = []
        next_index = index + 1

        while next_index < len(lines):
            next_line = lines[next_index]
            if GPAY_BLOCK_DATE_PATTERN.match(next_line):
                break
            if next_line.lower().startswith(GPAY_BLOCK_STOP_PREFIXES):
                break
            block_lines.append(next_line)
            next_index += 1

        parsed = parse_gpay_statement_block(date_text, block_lines)
        if parsed:
            transactions.append(parsed)

        index = next_index

    return transactions


def extract_text_with_pymupdf(file_bytes: bytes) -> str:
    if fitz is None:  # pragma: no cover
        return ""

    chunks: list[str] = []
    with fitz.open(stream=file_bytes, filetype="pdf") as document:
        for page in document:
            chunks.append(page.get_text())
    return "\n".join(chunks)


def collect_pdf_text_sources(file_bytes: bytes) -> list[str]:
    text_sources: list[str] = []

    if pdfplumber is not None:
        with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
            page_texts = [page.extract_text(x_tolerance=2, y_tolerance=3) or "" for page in pdf.pages]
        joined = "\n".join(page_texts).strip()
        if joined:
            text_sources.append(joined)

    if fitz is not None:
        fallback_text = extract_text_with_pymupdf(file_bytes).strip()
        if fallback_text:
            text_sources.append(fallback_text)

    if not text_sources:
        raise RuntimeError("No PDF parser is installed. Add pdfplumber or PyMuPDF to your environment.")

    return text_sources


def add_unique_transaction(
    transactions: list[dict[str, Any]],
    seen: set[tuple[str, str, str, float]],
    seen_by_identity: dict[tuple[str, str, float], int],
    parsed: dict[str, Any] | None,
) -> None:
    if not parsed:
        return

    raw_text = parsed.get('raw_text', '')
    if len(raw_text.split()) > 24:
        print(f"[FILTER LONG] {raw_text[:100]}")
        return
    bad_keywords = ('transaction statement', 'page ', 'statement period', 'sent and received')
    if any(k in raw_text.lower() for k in bad_keywords):
        print(f"[FILTER META] {raw_text[:100]}")
        return
    if len(parsed['name'].split()) > 10:
        print(f"[FILTER LONGNAME] {parsed['name']}")
        return

    key = (
        parsed["date"],
        parsed["name"].strip().lower(),
        parsed["type"],
        round(float(parsed["amount"]), 2),
    )
    if key in seen:
        return

    identity_key = (
        parsed["name"].strip().lower(),
        parsed["type"],
        round(float(parsed["amount"]), 2),
    )
    fallback_date = datetime.today().strftime("%Y-%m-%d")
    existing_index = seen_by_identity.get(identity_key)
    if existing_index is not None:
        existing = transactions[existing_index]
        existing_key = (
            existing["date"],
            existing["name"].strip().lower(),
            existing["type"],
            round(float(existing["amount"]), 2),
        )
        if existing["date"] == fallback_date and parsed["date"] != fallback_date:
            seen.discard(existing_key)
            transactions[existing_index] = parsed
            seen.add(key)
            return
        if parsed["date"] == fallback_date and existing["date"] != fallback_date:
            return

    seen.add(key)
    seen_by_identity[identity_key] = len(transactions)
    transactions.append(parsed)


def extract_transactions_from_pdf(file_bytes: bytes) -> list[dict[str, Any]]:
    transactions: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str, float]] = set()
    seen_by_identity: dict[tuple[str, str, float], int] = {}

    for text in collect_pdf_text_sources(file_bytes):
        for line in split_merged_pdf_text(text):
            add_unique_transaction(transactions, seen, seen_by_identity, parse_gpay_entry(line) or parse_bank_line(line))

        for parsed in parse_gpay_statement_blocks(text):
            add_unique_transaction(transactions, seen, seen_by_identity, parsed)

    return transactions


def parse_json_rows(file_bytes: bytes) -> list[dict[str, Any]]:
    decoded = file_bytes.decode("utf-8", errors="ignore")
    try:
        rows = json.loads(decoded)
    except json.JSONDecodeError as e:
        raise ValueError(f"Invalid JSON: {e}")
    if not isinstance(rows, list):
        raise ValueError("JSON root must be array of objects")
    transactions: list[dict[str, Any]] = []
    for row in rows:
        if not row:
            continue
        line_blob = " ".join(str(value) for value in row.values() if value)
        parsed_gpay = parse_gpay_entry(line_blob)
        if parsed_gpay:
            transactions.append(parsed_gpay)
            continue
        date_raw = get_alias_value(row, CSV_HEADER_ALIASES["date"])
        name_raw = get_alias_value(row, CSV_HEADER_ALIASES["name"])
        description_raw = get_alias_value(row, CSV_HEADER_ALIASES["description"])
        type_raw = get_alias_value(row, CSV_HEADER_ALIASES["type"])
        note_raw = get_alias_value(row, CSV_HEADER_ALIASES["user_note"])
        debit_raw = get_alias_value(row, CSV_HEADER_ALIASES["debit"])
        credit_raw = get_alias_value(row, CSV_HEADER_ALIASES["credit"])
        amount_raw = get_alias_value(row, CSV_HEADER_ALIASES["amount"])
        tx_type, amount = resolve_transaction_direction(
            amount_raw,
            debit_raw,
            credit_raw,
            type_raw,
            description_raw or name_raw,
            note_raw,
        )
        name = normalize_whitespace(name_raw or note_raw or description_raw)
        note_value = normalize_whitespace(note_raw or description_raw or "")
        if not name or amount <= 0:
            continue
        transactions.append(
            {
                "date": parse_display_date(date_raw),
                "category": detect_category(name, tx_type, note_value),
                "name": name,
                "user_note": note_value if note_value != name else "",
                "notes": "",
                "type": tx_type,
                "amount": amount,
                "raw_text": normalize_whitespace(line_blob),
            }
        )
    return transactions


def parse_csv_rows(file_bytes: bytes) -> list[dict[str, Any]]:
    decoded = file_bytes.decode("utf-8-sig", errors="ignore")
    reader = csv.DictReader(io.StringIO(decoded))
    transactions: list[dict[str, Any]] = []

    for row in reader:
        if not row:
            continue

        line_blob = " ".join(str(value) for value in row.values() if value)
        parsed_gpay = parse_gpay_entry(line_blob)
        if parsed_gpay:
            transactions.append(parsed_gpay)
            continue

        date_raw = get_alias_value(row, CSV_HEADER_ALIASES["date"])
        name_raw = get_alias_value(row, CSV_HEADER_ALIASES["name"])
        description_raw = get_alias_value(row, CSV_HEADER_ALIASES["description"])
        type_raw = get_alias_value(row, CSV_HEADER_ALIASES["type"])
        note_raw = get_alias_value(row, CSV_HEADER_ALIASES["user_note"])
        debit_raw = get_alias_value(row, CSV_HEADER_ALIASES["debit"])
        credit_raw = get_alias_value(row, CSV_HEADER_ALIASES["credit"])
        amount_raw = get_alias_value(row, CSV_HEADER_ALIASES["amount"])

        tx_type, amount = resolve_transaction_direction(
            amount_raw,
            debit_raw,
            credit_raw,
            type_raw,
            description_raw or name_raw,
            note_raw,
        )
        name = normalize_whitespace(name_raw or note_raw or description_raw)
        note_value = normalize_whitespace(note_raw or description_raw or "")
        if not name or amount <= 0:
            continue

        transactions.append(
            {
                "date": parse_display_date(date_raw),
                "category": detect_category(name, tx_type, note_value),
                "name": name,
                "user_note": note_value if note_value != name else "",
                "notes": "",
                "type": tx_type,
                "amount": amount,
                "raw_text": normalize_whitespace(line_blob),
            }
        )

    return transactions


app = Flask(__name__)
if CORS is not None:
    CORS(app)


@app.get("/api/health")
def health() -> Any:
    database_name = repository.config.mysql_database if repository.config.engine == "mysql" else repository.config.sqlite_path.name
    return jsonify(
        {
            "status": "ok",
            "database": {
                "engine": repository.config.engine,
                "name": database_name,
            },
        }
    )


@app.get("/api/bootstrap")
def bootstrap() -> Any:
    return jsonify(
        {
            "transactions": repository.list_transactions(),
            "categories": repository.list_categories(),
            "transaction_summary": repository.get_transaction_totals(),
        }
    )


@app.get("/api/categories")
def list_categories() -> Any:
    return jsonify(repository.list_categories())


@app.post("/api/categories")
def create_category() -> Any:
    payload = request.get_json(silent=True) or {}
    name = normalize_whitespace(str(payload.get("name", "")))
    category_type = str(payload.get("type", "expense")).lower()
    if not name:
        return jsonify({"error": "Category name is required"}), 400
    if category_type not in {"income", "expense", "both"}:
        return jsonify({"error": "Invalid category type"}), 400
    try:
        category = repository.add_category(name, category_type)
    except RepositoryConflictError as exc:
        return jsonify({"error": str(exc)}), 409
    return jsonify(category), 201


@app.delete("/api/categories/<int:category_id>")
def remove_category(category_id: int) -> Any:
    repository.delete_category(category_id)
    return jsonify({"success": True})


@app.get("/api/transactions")
def list_transactions() -> Any:
    filters = {
        "type": request.args.get("type", ""),
        "search": request.args.get("search", ""),
    }
    return jsonify(repository.list_transactions(filters))


@app.get("/api/transactions/summary")
def transaction_summary() -> Any:
    filters = {
        "type": request.args.get("type", ""),
        "search": request.args.get("search", ""),
    }
    return jsonify(repository.get_transaction_totals(filters))


@app.post("/api/transactions")
def create_transaction() -> Any:
    payload = request.get_json(silent=True) or {}
    try:
        transaction = repository.create_transaction(build_transaction_payload(payload))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except RepositoryConflictError as exc:
        return jsonify({"error": str(exc)}), 409
    return jsonify(transaction), 201


@app.put("/api/transactions/<int:transaction_id>")
def update_transaction(transaction_id: int) -> Any:
    payload = request.get_json(silent=True) or {}
    current = repository.get_transaction(transaction_id)
    if not current:
        return jsonify({"error": "Transaction not found"}), 404

    merged_source = {**current, **payload}
    try:
        transaction = repository.update_transaction(transaction_id, build_transaction_payload(merged_source))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except RepositoryConflictError as exc:
        return jsonify({"error": str(exc)}), 409
    return jsonify(transaction)


@app.delete("/api/transactions/<int:transaction_id>")
def remove_transaction(transaction_id: int) -> Any:
    repository.delete_transaction(transaction_id)
    return jsonify({"success": True})


@app.delete("/api/transactions")
def remove_all_transactions() -> Any:
    repository.clear_transactions()
    return jsonify({"success": True})


@app.post("/api/transactions/upload")
def upload_transactions() -> Any:
    file = request.files.get("file")
    if not file or not file.filename:
        return jsonify({"error": "Please choose a CSV or PDF file"}), 400

    extension = Path(file.filename).suffix.lower()
    file_bytes = file.read()

    print(f"[UPLOAD] Processing {file.filename} ({len(file_bytes)} bytes, ext: {extension})")
    
    try:
        if extension == ".csv":
            parsed = parse_csv_rows(file_bytes)
            print(f"[EXTRACT CSV] {len(parsed)} transactions")
            if parsed:
                print(f"[SAMPLE CSV] {parsed[0]}")
        elif extension == ".pdf":
            parsed = extract_transactions_from_pdf(file_bytes)
            print(f"[EXTRACT PDF] {len(parsed)} transactions")
            if parsed:
                print(f"[SAMPLE PDF] {parsed[0]}")
        elif extension == ".json":
            parsed = parse_json_rows(file_bytes)
            print(f"[EXTRACT JSON] {len(parsed)} transactions")
            if parsed:
                print(f"[SAMPLE JSON] {parsed[0]}")
        else:
            return jsonify({"error": "Only CSV, PDF, JSON uploads are supported"}), 400
    except Exception as exc:
        return jsonify({"error": f"Upload parsing failed: {exc}"}), 400

    if not parsed:
        return jsonify({"error": "No transactions were detected in the uploaded file"}), 400

    try:
        payloads = [build_transaction_payload(item) for item in parsed]
        print(f"[SAVE] Inserting {len(payloads)} transactions to DB")
        result = repository.create_transactions_bulk(payloads)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except RepositoryConflictError as exc:
        return jsonify({"error": str(exc)}), 409
    except Exception as exc:
        print(f"[SAVE ERROR] {exc}")
        return jsonify({"error": f"Transaction import failed: {exc}"}), 500

    print(
        f"[SAVE COMPLETE] Inserted {result['inserted_count']} transactions, "
        f"skipped {result['duplicate_count']} duplicates"
    )
    return jsonify({**result, "count": result["inserted_count"]}), 201


@app.post("/api/import-state")
def import_state() -> Any:
    payload = request.get_json(silent=True) or {}
    categories = payload.get("categories") or [{"name": name, "type": category_type} for name, category_type in DEFAULT_CATEGORIES]
    transactions = payload.get("transactions") or []
    repository.replace_transactions_and_categories(categories, transactions)
    return jsonify({"success": True})


def initialize() -> None:
    if repository.config.engine == "mysql":
        ensure_mysql_database(repository.config)
    repository.init_db()


initialize()


if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=int(os.getenv("PORT", "5000")))
