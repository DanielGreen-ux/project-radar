import sqlite3

conn = sqlite3.connect("project_radar.db")
rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
for row in rows:
    print(row[0])