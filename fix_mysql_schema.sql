USE finance_tracker;

ALTER TABLE transactions
  ADD COLUMN notes TEXT NOT NULL DEFAULT '' AFTER user_note;

ALTER TABLE transactions
  ADD UNIQUE KEY uq_transactions_date_name_amount (date, name, amount);

SHOW INDEX FROM transactions;
