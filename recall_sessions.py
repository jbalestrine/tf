import glob
import os
import sqlite3

def main():
    db_files = sorted(
        set(glob.glob("data/**/*.db", recursive=True) + glob.glob("*.db"))
    )
    if not db_files:
        print("No SQLite memory databases found yet.")
        return

    found_any = False
    for db_path in db_files:
        try:
            conn = sqlite3.connect(db_path)
            tables = [
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                ).fetchall()
            ]
            for table in tables:
                cols = [
                    c[1] for c in conn.execute(f"PRAGMA table_info({table})").fetchall()
                ]
                rows = conn.execute(
                    f"SELECT * FROM {table} ORDER BY rowid DESC LIMIT 15"
                ).fetchall()
                if rows:
                    found_any = True
                    print(f"[{os.path.basename(db_path)} -> {table}] ({len(rows)} recent)")
                    for row in reversed(rows):
                        summary = " | ".join(
                            f"{k}={v}" for k, v in zip(cols, row) if v not in (None, "")
                        )
                        print(f"  - {summary[:220]}")
            conn.close()
        except Exception as exc:
            print(f"[{db_path}] skipped: {exc}")

    if not found_any:
        print("SQLite memory databases exist, but no chat or profile rows are saved yet.")

if __name__ == "__main__":
    main()
