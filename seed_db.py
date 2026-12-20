from src.db import V1_DB, connect
from src.queries import load

conn = connect(V1_DB)
cursor = conn.cursor()

cursor.execute(load("v1_create_cloudshield_status"))
cursor.execute(load("v1_create_autopilot_status"))

cursor.execute(load("v1_insert_cloudshield_status"))
cursor.execute(load("v1_insert_autopilot_status"))

conn.commit()
conn.close()
print("Database seeded successfully!")
