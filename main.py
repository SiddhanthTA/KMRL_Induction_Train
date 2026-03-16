# from turtle import update

# from xgboost import train

from fastapi import FastAPI, Depends
from sqlalchemy.orm import Session
import models, schemas, crud, induction
from database import engine, SessionLocal, Base

from fastapi import File,UploadFile
import csv
from io import StringIO

Base.metadata.create_all(bind=engine)

# app = FastAPI()

from fastapi.middleware.cors import CORSMiddleware

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

        

@app.get("/trains", response_model=list[schemas.TrainResponse])
def read_trains(db: Session = Depends(get_db)):
    return crud.get_trains(db)

@app.post("/trains")
def add_train(train: schemas.TrainBase, db: Session = Depends(get_db)):
    return crud.create_train(db, train)

from fastapi import Query

from datetime import datetime
import json

@app.get("/generate-induction")
def generate_induction(
    traffic_level: int = Query(3, ge=1, le=5),
    db: Session = Depends(get_db)
):
    trains = crud.get_trains(db)

    result = induction.evaluate_trains(
        trains,
        traffic_level=traffic_level
    )

    # Create audit log entry
    log_entry = models.InductionLog(
        traffic_level=traffic_level,
        service_trains=json.dumps([t["train"] for t in result["service"]]),
        standby_trains=json.dumps([t["train"] for t in result["standby"]]),
        maintenance_trains=json.dumps([t["train"] for t in result["maintenance"]])
    )

    db.add(log_entry)

    # Auto-clear override
    for train in trains:
        if train.override_status is not None:
            train.override_status = None

    db.commit()

    return result

@app.post("/upload-branding")
async def upload_branding(file: UploadFile = File(...), db: Session = Depends(get_db)):

        contents = await file.read()
        decoded = contents.decode("utf-8")
        csv_reader = csv.DictReader(StringIO(decoded))

        updated = 0
        unknown_trains = []
        invalid_rows = []

        for row in csv_reader:
            try:
                name = row["name"]
                is_branded = bool(int(row["is_branded"]))
                total = float(row["contract_total_exposure"])
                achieved = float(row["exposure_achieved"])
                days = int(row["contract_days_remaining"])

                if total < 0 or achieved < 0:
                    invalid_rows.append(row)
                    continue

            except Exception:
                invalid_rows.append(row)
                continue

            train = db.query(models.Train).filter(models.Train.name == name).first()

            if train:
                train.is_branded = is_branded
                train.contract_total_exposure = total
                train.exposure_achieved = achieved
                train.contract_days_remaining = days
                updated += 1
            else:
                unknown_trains.append(name)

        db.commit()

        return {
            "updated_trains": updated,
            "unknown_trains": unknown_trains,
            "invalid_rows": invalid_rows
        }

@app.delete("/reset-database")
def reset_database(db: Session = Depends(get_db)):
    crud.delete_all_trains(db)
    return {"message": "All trains deleted successfully"}

from pydantic import BaseModel

class MaximoUpdate(BaseModel):
    train_name: str
    open_job_card: bool | None = None
    # fitness_valid: bool | None = None
    fitness_rs: bool | None = None
    fitness_signalling: bool | None = None
    fitness_telecom: bool | None = None
    fitness_rs_expiry_days: int | None = None
    fitness_signalling_expiry_days: int | None = None
    fitness_telecom_expiry_days: int | None = None


@app.patch("/maximo-update")
def maximo_update(update: MaximoUpdate, db: Session = Depends(get_db)):
    train = db.query(models.Train).filter(models.Train.name == update.train_name).first()

    if not train:
        return {"error": "Train not found"}

    if update.open_job_card is not None:
        train.open_job_card = update.open_job_card

    # if update.fitness_valid is not None:
    #     train.fitness_valid = update.fitness_valid

    if update.fitness_rs is not None:
      train.fitness_rs = update.fitness_rs

    if update.fitness_signalling is not None:
      train.fitness_signalling = update.fitness_signalling

    if update.fitness_telecom is not None:
       train.fitness_telecom = update.fitness_telecom

    if update.fitness_rs_expiry_days is not None:
       train.fitness_rs_expiry_days = update.fitness_rs_expiry_days

    if update.fitness_signalling_expiry_days is not None:
        train.fitness_signalling_expiry_days = update.fitness_signalling_expiry_days

    if update.fitness_telecom_expiry_days is not None:
        train.fitness_telecom_expiry_days = update.fitness_telecom_expiry_days

    db.commit()
    return {"message": "Maximo data updated"}

from pydantic import BaseModel, Field

class IoTUpdate(BaseModel):
    train_name: str
    sensor_alert: bool | None = None
    mileage: float | None = Field(default=None,ge=0)


@app.patch("/iot-update")
def iot_update(update: IoTUpdate, db: Session = Depends(get_db)):
    train = db.query(models.Train).filter(models.Train.name == update.train_name).first()

    if not train:
        return {"error": "Train not found"}

    if update.sensor_alert is not None:
        train.sensor_alert = update.sensor_alert

    if update.mileage is not None:
        train.mileage = update.mileage

    db.commit()
    return {"message": "IoT data updated"}

class CleaningUpdate(BaseModel):
    train_name: str
    days_since_cleaning: int = Field(..., ge=0,le=30)


@app.patch("/cleaning-update")
def cleaning_update(update: CleaningUpdate, db: Session = Depends(get_db)):

    train = db.query(models.Train).filter(models.Train.name == update.train_name).first()

    if not train:
        return {"error": "Train not found"}

    train.days_since_cleaning = update.days_since_cleaning

    db.commit()

    return {"message": "Cleaning data updated"}


from typing import Literal
class SupervisorUpdate(BaseModel):
    train_name: str
    override_status: Literal["standby","maintenance"]# "standby" or "maintenance"


@app.patch("/supervisor-update")
def supervisor_update(update: SupervisorUpdate, db: Session = Depends(get_db)):

    train = db.query(models.Train).filter(models.Train.name == update.train_name).first()

    if not train:
        return {"error": "Train not found"}

    if update.override_status not in ["standby", "maintenance"]:
        return {"error": "Invalid override status"}

    train.override_status = update.override_status
    db.commit()

    return {"message": "Supervisor override applied"}


@app.get("/induction-logs")
def get_induction_logs(db: Session = Depends(get_db)):
    logs = db.query(models.InductionLog).all()

    return [
        {
            "id": log.id,
            "timestamp": log.timestamp,
            "traffic_level": log.traffic_level,
            "service": json.loads(log.service_trains),
            "standby": json.loads(log.standby_trains),
            "maintenance": json.loads(log.maintenance_trains),
        }
        for log in logs
    ]

import random

@app.post("/populate-database")
def populate_database(db: Session = Depends(get_db)):

    # Clear existing trains
    db.query(models.Train).delete()

    for i in range(1, 11):
        is_branded=random.choice([True, False])

        if is_branded:
            total=random.uniform(50, 150)
            achieved=random.uniform(0, total*0.8)
            days=random.randint(5,20)

        else:
            total=0
            achieved=0
            days=0
        train = models.Train(
            name=f"T-{i}",
            fitness_rs=random.choice([True, True, True, False]),
            fitness_signalling=random.choice([True, True, True, False]),
            fitness_telecom=random.choice([True, True, True, False]),
            fitness_rs_expiry_days=random.randint(1, 30),
            fitness_signalling_expiry_days=random.randint(1, 30),
            fitness_telecom_expiry_days=random.randint(1, 30),
            open_job_card=random.choice([False, False, True]),
            days_since_cleaning=random.randint(0, 10),
            # cleaning_completed=random.choice([True, True, False]),
            sensor_alert=False,
            mileage=random.randint(1000, 35000),
            # branding_priority=random.randint(0, 10),
            # contract_total_exposure=random.uniform(50, 150),
            # exposure_achieved=random.uniform(0, 40)
            is_branded=is_branded,
            contract_total_exposure=total,
            exposure_achieved=achieved,
            contract_days_remaining=days,
            override_status=None
        )

        db.add(train)

    db.commit()

    return {"message": "10 sample trains created successfully"}


@app.get("/cleaning-plan")
def get_cleaning_plan():
    from induction import LAST_CLEANING_PLAN
    return {
        "cleaning_trains": LAST_CLEANING_PLAN
    }

@app.get("/depot-layout")
def get_depot_layout():
    from induction import LAST_DEPOT_LAYOUT
    return LAST_DEPOT_LAYOUT