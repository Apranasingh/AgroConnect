import sqlite3
import os

# Path to your database
db_path = os.path.join("instance", "database.db")

# Connect to the database
conn = sqlite3.connect(db_path)
cursor = conn.cursor()

# Function to check if a column exists
def column_exists(table_name, column_name):
    cursor.execute(f"PRAGMA table_info({table_name})")
    columns = [col[1] for col in cursor.fetchall()]
    return column_name in columns

# Add columns if they don't exist
if not column_exists("crop_issue", "user_id"):
    cursor.execute("ALTER TABLE crop_issue ADD COLUMN user_id INTEGER")
    print("✅ Added column: user_id")

if not column_exists("crop_issue", "disease_name"):
    cursor.execute("ALTER TABLE crop_issue ADD COLUMN disease_name VARCHAR(100)")
    print("✅ Added column: disease_name")

if not column_exists("crop_issue", "cure"):
    cursor.execute("ALTER TABLE crop_issue ADD COLUMN cure TEXT")
    print("✅ Added column: cure")

conn.commit()
conn.close()

print("🎯 Migration completed successfully!")
