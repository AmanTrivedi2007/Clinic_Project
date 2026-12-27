
import threading
from datetime import datetime, date, timedelta, time
from time import monotonic
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field
from postgrest.exceptions import APIError


from database import supabase




app = FastAPI(title="Clinic Appointment API")


# --------------------------------------------------
# CACHE CONFIGURATION
# --------------------------------------------------

# One cached appointment date per clinic
clinic_slots = {}

# clinic_id -> (appointment_date, time_loaded)
loaded_at = {}

# One lock per clinic
clinic_locks = {}

CACHE_TTL = 30

CLINIC_TIMEZONE = ZoneInfo("Asia/Kolkata")


# --------------------------------------------------
# REQUEST MODELS
# --------------------------------------------------

class GenerateSlotsRequest(BaseModel):
    clinic_id: str
    appointment_date: date


class BookingRequest(BaseModel):
    clinic_id: str
    appointment_date: date
    start_time: time

    patient_name: str = Field(min_length=2, max_length=150)
    patient_mobile: str = Field(pattern=r"^\+?[0-9]{10,15}$")
    patient_email: str | None = None


# --------------------------------------------------
# LOCK MANAGEMENT
# --------------------------------------------------

def get_lock(clinic_id: str):
    return clinic_locks.setdefault(clinic_id, threading.Lock())


# --------------------------------------------------
# VALIDATION
# --------------------------------------------------

def validate_appointment_date(appointment_date: date):

    today = datetime.now(CLINIC_TIMEZONE).date()

    if appointment_date < today:
        raise HTTPException(
            status_code=400,
            detail="Past appointment dates are not allowed"
        )


# --------------------------------------------------
# SLOT GENERATION
# --------------------------------------------------

def build_slots(
    appointment_date: date,
    opening_time: time,
    closing_time: time,
    duration: int
):

    if duration <= 0:
        raise HTTPException(400, "Slot duration must be positive")

    if closing_time <= opening_time:
        raise HTTPException(400, "Invalid clinic timings")

    current = datetime.combine(appointment_date, opening_time)
    closing = datetime.combine(appointment_date, closing_time)

    slots = []

    while current + timedelta(minutes=duration) <= closing:

        slot_end = current + timedelta(minutes=duration)

        slots.append({
            "index": len(slots),
            "start": current.strftime("%H:%M"),
            "end": slot_end.strftime("%H:%M"),
            "status": "available"
        })

        current = slot_end

    return slots


# --------------------------------------------------
# DATABASE QUERY HANDLER
# --------------------------------------------------

def run_query(query):

    try:
        result = query.execute()
        return result.data

    except APIError as error:

        # PostgreSQL duplicate-key error
        if getattr(error, "code", None) == "23505":
            raise HTTPException(
                status_code=409,
                detail="Slot is already booked"
            )

        print("Supabase error:", error)

        raise HTTPException(
            status_code=503,
            detail="Database operation failed"
        )

    except HTTPException:
        raise

    except Exception as error:

        print("Database error:", error)

        raise HTTPException(
            status_code=503,
            detail="Database unavailable"
        )


# --------------------------------------------------
# LOAD CLINIC SLOTS
# --------------------------------------------------

# Call this function while holding the clinic lock.

def load_clinic(clinic_id: str, appointment_date: date, force=False):

    validate_appointment_date(appointment_date)

    entry = loaded_at.get(clinic_id)

    # Check whether the cache is still valid
    if (
        not force
        and entry
        and entry[0] == appointment_date
        and monotonic() - entry[1] < CACHE_TTL
    ):
        return clinic_slots[clinic_id]

    # ----------------------------------------------
    # STEP 1: Fetch clinic information
    # ----------------------------------------------

    clinic_rows = run_query(
        supabase.table("clinics")
        .select(
            "id, opening_time, closing_time, "
            "slot_duration_minutes, is_enabled"
        )
        .eq("id", clinic_id)
        .limit(1)
    )

    if not clinic_rows:
        clinic_slots.pop(clinic_id, None)
        loaded_at.pop(clinic_id, None)

        raise HTTPException(
            status_code=404,
            detail="Clinic not found"
        )

    clinic = clinic_rows[0]

    # Do not allow disabled clinics to offer appointments
    if not clinic["is_enabled"]:
        clinic_slots.pop(clinic_id, None)
        loaded_at.pop(clinic_id, None)

        raise HTTPException(
            status_code=403,
            detail="This clinic is currently disabled"
        )

    # ----------------------------------------------
    # STEP 2: Generate all slots
    # ----------------------------------------------

    opening_time = time.fromisoformat(clinic["opening_time"])
    closing_time = time.fromisoformat(clinic["closing_time"])

    slots = build_slots(
        appointment_date,
        opening_time,
        closing_time,
        clinic["slot_duration_minutes"]
    )

    # ----------------------------------------------
    # STEP 3: Fetch existing appointments
    # ----------------------------------------------

    appointment_rows = run_query(
        supabase.table("appointments")
        .select("start_time")
        .eq("clinic_id", clinic_id)
        .eq("appointment_date", appointment_date.isoformat())
        .neq("status", "cancelled")
    )

    booked_times = {
        time.fromisoformat(row["start_time"]).strftime("%H:%M")
        for row in appointment_rows
    }

    # ----------------------------------------------
    # STEP 4: Mark booked slots
    # ----------------------------------------------

    for slot in slots:

        if slot["start"] in booked_times:
            slot["status"] = "booked"

    # ----------------------------------------------
    # STEP 5: Save everything in cache
    # ----------------------------------------------

    clinic_slots[clinic_id] = slots

    loaded_at[clinic_id] = (
        appointment_date,
        monotonic()
    )

    return slots


# --------------------------------------------------
# ENDPOINT 1: GENERATE / REFRESH CLINIC SLOTS
# --------------------------------------------------

@app.post("/generate-slots")
def generate_slots(request: GenerateSlotsRequest):

    validate_appointment_date(request.appointment_date)

    with get_lock(request.clinic_id):

        # Force refresh from Supabase
        slots = load_clinic(
            request.clinic_id,
            request.appointment_date,
            force=True
        )

    return {
        "message": "Slots generated successfully",
        "clinic_id": request.clinic_id,
        "appointment_date": request.appointment_date,
        "total_slots": len(slots),
        "slots": slots
    }


# --------------------------------------------------
# ENDPOINT 2: VIEW CLINIC SLOTS
# --------------------------------------------------

@app.get("/clinic-slots/{clinic_id}")
def get_clinic_slots(
    clinic_id: str,
    appointment_date: date = Query(...)
):

    validate_appointment_date(appointment_date)

    with get_lock(clinic_id):

        slots = load_clinic(
            clinic_id,
            appointment_date
        )

    return {
        "clinic_id": clinic_id,
        "appointment_date": appointment_date,
        "total_slots": len(slots),
        "available_slots": sum(
            slot["status"] == "available" for slot in slots
        ),
        "booked_slots": sum(
            slot["status"] == "booked" for slot in slots
        ),
        "slots": slots
    }


# --------------------------------------------------
# ENDPOINT 4: VIEW CLINIC APPOINTMENTS
# --------------------------------------------------

@app.get("/clinic-appointments/{clinic_id}")
def get_clinic_appointments(
    clinic_id: str,
    appointment_date: date = Query(...)
):

    rows = run_query(
        supabase.table("appointments")
        .select("*")
        .eq("clinic_id", clinic_id)
        .eq("appointment_date", appointment_date.isoformat())
        .order("start_time")
    )

    return {
        "clinic_id": clinic_id,
        "appointment_date": appointment_date,
        "total_appointments": len(rows),
        "appointments": rows
    }

@app.post("/refresh-cache/{clinic_id}")
def refresh_cache(
    clinic_id: str,
    appointment_date: date
):
    try:
        # Force refresh from Supabase
        slots = load_clinic(
            clinic_id,
            appointment_date,
            force=True
        )

        return {
            "message": "Cache refreshed successfully",
            "clinic_id": clinic_id,
            "appointment_date": appointment_date,
            "slots": slots
        }

    except HTTPException:
        raise

    except Exception as error:
        print("Cache refresh error:", error)
        raise HTTPException(
            status_code=500,
            detail="Unable to refresh cache"
        )