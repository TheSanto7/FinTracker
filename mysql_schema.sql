CREATE DATABASE IF NOT EXISTS `finance_tracker`
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE `finance_tracker`;

CREATE TABLE IF NOT EXISTS categories (
    id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(255) NOT NULL UNIQUE,
    type ENUM('income', 'expense', 'both') NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS transactions (
    id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    date DATE NOT NULL,
    category VARCHAR(255) NOT NULL,
    name VARCHAR(255) NOT NULL DEFAULT '',
    user_note TEXT NOT NULL,
    notes TEXT NOT NULL,
    type ENUM('income', 'expense') NOT NULL,
    amount DECIMAL(12, 2) NOT NULL,
    raw_text LONGTEXT NOT NULL,
    created_at VARCHAR(32) NOT NULL,
    updated_at VARCHAR(32) NOT NULL,
    INDEX idx_transactions_date (date),
    INDEX idx_transactions_category (category),
    INDEX idx_transactions_type (type),
    UNIQUE KEY uq_transactions_date_name_amount (date, name, amount)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
