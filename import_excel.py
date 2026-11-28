"""Load temperature_data.xlsx into SQL and mine each row into the encrypted blockchain."""
import sys
import pandas as pd
import app

file = sys.argv[1] if len(sys.argv) > 1 else "temperature_data.xlsx"
df = pd.read_excel(file, dtype={"measured_at": str})

app.init_db(reset=True, seed=False)          # empty tables, no random data
conn = app.db()
for _, r in df.iterrows():
    app.add_reading(conn, r["sensor"], float(r["temperature"]), r["measured_at"])
conn.commit()
conn.close()
print(f"Imported {len(df)} rows into SQL and the blockchain.")
