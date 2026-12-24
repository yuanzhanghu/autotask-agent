#!/usr/bin/env python3
"""
Query autotask.db: lists tables, schema, and pretty-prints configs data.
Usage: python3 db_query.py [db_path]
Defaults to ./autotask.db in cwd.
"""
import sqlite3
import json
import sys
import os

db_path = sys.argv[1] if len(sys.argv) > 1 else '~/autotask.db'
db_path = os.path.expanduser(db_path)
db_path = os.path.abspath(db_path)

if not os.path.exists(db_path):
    print(f"Error: {db_path} not found.")
    sys.exit(1)

print(f"Querying DB: {db_path}")

conn = sqlite3.connect(db_path)
cursor = conn.cursor()

# Tables
cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
tables = [row[0] for row in cursor.fetchall()]
print("\nTables:", tables)

for table in tables:
    print(f"\n=== {table} Schema ===")
    cursor.execute(f"PRAGMA table_info({table});")
    for col in cursor.fetchall():
        print(f"  {col[1]} ({col[2]}) {'PRIMARY KEY' if col[5] else ''}")

    print(f"\n{table} Data:")
    cursor.execute(f"SELECT * FROM {table}")
    rows = cursor.fetchall()
    if not rows:
        print("  (empty)")
        continue

    if table == 'configs':
        for row in rows:
            key, vjson = row
            val = json.loads(vjson)
            print(f"\n  {key}:")
            print(json.dumps(val, indent=2))
    else:
        for row in rows:
            print("  ", row)

conn.close()
print("\nDone.")
