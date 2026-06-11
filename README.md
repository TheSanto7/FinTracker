# FinTrack Unified Project

`pro-1` is now the main combined project.

- The React + Flask finance tracker stays as the primary app.
- The useful Google Pay PDF parsing approach from `g-pay` has been folded into the Flask upload pipeline as a fallback parser.
- The backend now supports both `SQLite` and `MySQL` through environment variables.

## Project layout

- `src/` - React frontend
- `app.py` - Flask API
- `database.py` - shared SQLite/MySQL repository layer
- `migrate_sqlite_to_mysql.py` - one-time migration from `finance_tracker.db` to MySQL
- `mysql_schema.sql` - optional schema for MySQL Workbench

## Run locally

The backend now auto-loads configuration from `.env`.

1. Install frontend packages:

```powershell
npm install
```

2. Install backend packages:

```powershell
pip install -r requirements.txt
```

3. Start the Flask API:

```powershell
python app.py
```

4. Start the React app:

```powershell
npm run dev
```

The Vite frontend uses the Flask API through the `/api` proxy on port `5000`.

## Database modes

### SQLite

SQLite remains the default.

```env
DB_ENGINE=sqlite
SQLITE_DB_PATH=finance_tracker.db
```

### MySQL

MySQL is now preconfigured in `.env` for your local machine. If you need to change it later, update:

```env
DB_ENGINE=mysql
MYSQL_HOST=127.0.0.1
MYSQL_PORT=3306
MYSQL_USER=root
MYSQL_PASSWORD=your_password_here
MYSQL_DATABASE=finance_tracker
```

The app will create the MySQL database automatically if the configured MySQL user has permission.

## Migrate existing SQLite data to MySQL

After setting `DB_ENGINE=mysql` and the `MYSQL_*` variables, or after editing `.env`:

```powershell
python migrate_sqlite_to_mysql.py --sqlite-path finance_tracker.db
```

## MySQL Workbench

See [docs/mysql-workbench-setup.md](docs/mysql-workbench-setup.md) for a step-by-step setup and migration guide.
