
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from datetime import datetime, date, timedelta, time

app = FastAPI()

# Shared memory for all clinic slots
clinic_slots = {}


# Request model for generating slots
class SlotRequest(BaseModel):
    clinic_id: str
    opening_time: time
    closing_time: time
    duration: int


# Request model for booking a slot
class BookingRequest(BaseModel):
    clinic_id: str
    slot_index: int

class RestoreCacheRequest(BaseModel):
    clinic_id: str
    opening_time: time
    closing_time: time
    duration: int
    booked_slots: list[time] = Field(default_factory=list)
    
# Endpoint 1: Generate slots
@app.post("/generate-slots")
def generate_slots(request: SlotRequest):

    # Validate input
    if request.duration <= 0:
        raise HTTPException(400, "Duration must be positive")

    if request.closing_time <= request.opening_time:
        raise HTTPException(400, "Closing time must be after opening time")

    # Convert times into datetime objects for calculations
    current = datetime.combine(date.today(), request.opening_time)
    closing = datetime.combine(date.today(), request.closing_time)

    slots = []

    # Generate slots
    while current + timedelta(minutes=request.duration) <= closing:

        slot_end = current + timedelta(minutes=request.duration)

        slots.append({
            "index": len(slots),
            "start": current.strftime("%H:%M"),
            "end": slot_end.strftime("%H:%M"),
            "status": "available"
        })

        current = slot_end

    # Save generated slots using clinic ID
    clinic_slots[request.clinic_id] = slots

    return {
        "clinic_id": request.clinic_id,
        "total_slots": len(slots),
        "slots": slots
    }


# Endpoint 2: Book a slot
@app.post("/book-slot")
def book_slot(request: BookingRequest):

    # Check whether clinic exists
    if request.clinic_id not in clinic_slots:
        raise HTTPException(404, "Clinic slots not found")

    slots = clinic_slots[request.clinic_id]

    # Check whether index exists
    if request.slot_index < 0 or request.slot_index >= len(slots):
        raise HTTPException(404, "Invalid slot index")

    # Check whether already booked
    if slots[request.slot_index]["status"] == "booked":
        raise HTTPException(400, "Slot is already booked")

    # Mark slot as booked
    slots[request.slot_index]["status"] = "booked"

    return {
        "message": "Slot booked successfully",
        "slot": slots[request.slot_index]
    }

@app.post("/restore-clinic-cache")
def restore_clinic_cache(request: RestoreCacheRequest):

    # Step 1: Reuse the existing slot-generation function
    slot_request = SlotRequest(
        clinic_id=request.clinic_id,
        opening_time=request.opening_time,
        closing_time=request.closing_time,
        duration=request.duration
    )

    generated_data = generate_slots(slot_request)

    # Step 2: Get the generated slots from the cache
    slots = clinic_slots[request.clinic_id]

    # Step 3: Update the status of previously booked slots
    booked_times = set(request.booked_slots)

    valid_slot_times = {time.fromisoformat(slot["start"]) for slot in slots}

    invalid_times = booked_times - valid_slot_times

    if invalid_times:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid booked slots: {sorted(map(str, invalid_times))}"
        )

    for slot in slots:
        slot_start = time.fromisoformat(slot["start"])

        if slot_start in booked_times:
            slot["status"] = "booked"

    # Step 4: Return the updated cache
    return {
        "message": "Clinic cache restored successfully",
        "clinic_id": request.clinic_id,
        "total_slots": len(slots),
        "booked_count": len(booked_times),
        "available_count": len(slots) - len(booked_times),
        "slots": slots
    }

# Endpoint 4: View all clinic slots
@app.get("/clinic-slots/{clinic_id}")
def get_clinic_slots(clinic_id: str):

    if clinic_id not in clinic_slots:
        raise HTTPException(404, "Clinic not found")

    return {
        "clinic_id": clinic_id,
        "slots": clinic_slots[clinic_id]
    }
