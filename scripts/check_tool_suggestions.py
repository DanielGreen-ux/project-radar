import sqlite3

conn = sqlite3.connect("project_radar.db")
cols = conn.execute("PRAGMA table_info(tool_suggestions)").fetchall()

print("Columns in tool_suggestions:")
for c in cols:
    print(f"  {c[1]:20s} {c[2]}")

indexes = conn.execute("PRAGMA index_list(tool_suggestions)").fetchall()
print("\nIndexes:")
for i in indexes:
    print(f"  {i[1]}")