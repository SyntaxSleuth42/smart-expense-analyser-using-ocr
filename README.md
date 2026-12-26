# Smart Expense Analyzer Using OCR

A Flask web application for extracting expense information from receipt images using Tesseract.js, allowing the user to review/correct the extracted data, categorize expenses, store records in SQLite, and view spending analytics.

## Features

- Receipt image upload
- OCR in the browser using Tesseract.js
- Merchant/date/total/tax/subtotal extraction
- Basic item extraction
- Automatic category suggestion
- User review and correction before saving
- Postgres (Vercel) or SQLite (local) database for expenses and expense items
- Dashboard with category and monthly spending charts
- Expense history and detail pages
- CSV export
- Delete saved expenses

## Run on your computer

```bash
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5000. Data is saved in SQLite (`instance/expenses.db`).
No Tesseract install is needed: OCR runs in the browser with Tesseract.js.

## Deploy on Vercel

1. Push this folder to a GitHub repository.
2. In Vercel, choose Add New > Project and import the repository.
3. In the project's Storage tab, add a Postgres database (Neon) and connect it. This sets `DATABASE_URL`.
4. In Settings > Environment Variables, add `SECRET_KEY` with a long random value.
5. Redeploy.

The app has no login, so anyone with the link can view and delete expenses.

## How it works

1. Tesseract.js reads the receipt image in the browser. The image is not uploaded.
2. Python regular expressions pick out the merchant, date, tax, totals and items.
3. A keyword classifier suggests a category.
4. You review and save the record, and the dashboard summarises it.

## Important note for the project report

OCR extraction is dependent on receipt quality, lighting, orientation, fonts and layout. Do not present an OCR accuracy figure in the report until you test the application with your actual receipt dataset.

## Suggested next improvements

- Add login/user accounts
- Add receipt image preview on the review page
- Improve receipt-specific parsing using more receipt templates
- Add a trained ML categorization model after collecting labeled data
- Add date/amount confidence scores
- Add monthly budget and alerts
