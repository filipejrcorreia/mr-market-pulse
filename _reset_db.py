from src.models.db import Base, engine, init_db
Base.metadata.drop_all(bind=engine)
print("All tables dropped.")
init_db()
print("Schema recreated clean.")
