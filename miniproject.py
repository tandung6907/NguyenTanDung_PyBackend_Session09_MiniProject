import re
from datetime import datetime, timezone
from typing import Optional

from fastapi import FastAPI, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

app = FastAPI(title="Team Task Management API")

ALLOWED_STATUSES = ("todo", "in_progress", "done")


class TaskCreateSchema(BaseModel):
    title: str = Field(..., min_length=3, max_length=150)
    description: str = Field(..., min_length=1)
    assignee: str = Field(..., min_length=2)
    priority: int = Field(..., ge=1, le=5)


class TaskUpdateSchema(TaskCreateSchema):
    status: str = Field(..., min_length=1)


class TaskPublicResponse(BaseModel):
    id: int
    title: str
    description: str
    assignee: str
    priority: int
    status: str
    created_at: str


class AppException(Exception):
    def __init__(self, status_code: int, message: str, error_code: str, technical_detail: str):
        self.status_code = status_code
        self.message = message
        self.error_code = error_code
        self.technical_detail = technical_detail


tasks_db: list[dict] = [
    {
        "id": 1,
        "title": "Thiet ke database Shop AI",
        "description": "Xay dung bang va toi uu index",
        "assignee": "QuyDev",
        "priority": 1,
        "status": "todo",
        "created_at": "2026-07-01T09:00:00Z",
        "internal_notes": "",
    },
    {
        "id": 2,
        "title": "Code bo API Authen",
        "description": "Trien khai filter verify JWT token",
        "assignee": "FixerQ",
        "priority": 2,
        "status": "done",
        "created_at": "2026-07-01T10:00:00Z",
        "internal_notes": "",
    },
]


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_envelope(status_code: int, message: str, data, error: Optional[str], path: str) -> dict:
    return {
        "statusCode": status_code,
        "message": message,
        "data": data,
        "error": error,
        "timestamp": now_iso(),
        "path": path,
    }


def find_task_by_id(task_id: int) -> Optional[dict]:
    return next((t for t in tasks_db if t["id"] == task_id), None)


def to_public_response(task: dict) -> dict:
    return TaskPublicResponse(**task).model_dump()


def calculate_team_metrics() -> tuple[int, int, float]:
    total_tasks = len(tasks_db)
    completed_tasks = len([t for t in tasks_db if t["status"] == "done"])
    completion_rate_percentage = round((completed_tasks / total_tasks) * 100, 2) if total_tasks > 0 else 0.0
    return total_tasks, completed_tasks, completion_rate_percentage


@app.exception_handler(AppException)
async def app_exception_handler(request: Request, exc: AppException):
    envelope = build_envelope(
        exc.status_code,
        exc.message,
        None,
        f"{exc.error_code}: {exc.technical_detail}",
        request.url.path,
    )
    return JSONResponse(status_code=exc.status_code, content=envelope)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    errors = exc.errors()
    has_priority_error = any(err.get("loc") and err["loc"][-1] == "priority" for err in errors)

    if has_priority_error:
        envelope = build_envelope(
            422,
            "Lỗi: Mức độ ưu tiên công việc không hợp lệ (Phải từ 1 đến 5)!",
            None,
            "ERR-TASK-02: Validation error: Priority field numerical bounds limits constraint violation. Value must be ge=1 and le=5.",
            request.url.path,
        )
        return JSONResponse(status_code=422, content=envelope)

    envelope = build_envelope(
        422,
        "Lỗi: Dữ liệu đầu vào sai định dạng hoặc thiếu trường bắt buộc!",
        None,
        "ERR-VAL-422: Gateway validation error: Input json parameters datatype hints mismatch or core required fields missing.",
        request.url.path,
    )
    return JSONResponse(status_code=422, content=envelope)


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    envelope = build_envelope(
        exc.status_code,
        "Lỗi: Yêu cầu không thể xử lý!",
        None,
        f"ERR-HTTP-{exc.status_code}: {exc.detail}",
        request.url.path,
    )
    return JSONResponse(status_code=exc.status_code, content=envelope)


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    envelope = build_envelope(
        500,
        "Lỗi: Hệ thống đang gặp sự cố, vui lòng thử lại sau!",
        None,
        "ERR-SYS-500: An unexpected internal server error occurred.",
        request.url.path,
    )
    return JSONResponse(status_code=500, content=envelope)


@app.get("/tasks")
def get_all_tasks(request: Request, status: Optional[str] = Query(default=None)):
    result = [t for t in tasks_db if t["status"] == status] if status else tasks_db
    data = [to_public_response(t) for t in result]
    envelope = build_envelope(200, "Lấy danh sách công việc thành công!", data, None, request.url.path)
    return JSONResponse(status_code=200, content=envelope)


@app.post("/tasks")
def create_task(task_in: TaskCreateSchema, request: Request):
    is_duplicate_title = any(t["title"] == task_in.title for t in tasks_db)
    if is_duplicate_title:
        raise AppException(
            400,
            "Lỗi: Tiêu đề công việc này đã tồn tại trong nhóm!",
            "ERR-TASK-01",
            "Task conflict: Title field values duplicates an existing record in the temporary database storage.",
        )

    new_task = {
        "id": max((t["id"] for t in tasks_db), default=0) + 1,
        "title": task_in.title,
        "description": task_in.description,
        "assignee": task_in.assignee,
        "priority": task_in.priority,
        "status": "todo",
        "created_at": now_iso(),
        "internal_notes": "",
    }
    tasks_db.append(new_task)

    envelope = build_envelope(201, "Tạo mới công việc nhóm thành công!", to_public_response(new_task), None, request.url.path)
    return JSONResponse(status_code=201, content=envelope)


@app.get("/tasks/search")
def search_tasks(request: Request, keyword: Optional[str] = Query(default=None), status: Optional[str] = Query(default=None)):
    result = tasks_db

    if keyword:
        pattern = re.compile(re.escape(keyword), re.IGNORECASE)
        result = [t for t in result if pattern.search(t["title"]) or pattern.search(t["assignee"])]

    if status:
        result = [t for t in result if t["status"] == status]

    data = {
        "total": len(result),
        "tasks": [to_public_response(t) for t in result],
    }
    envelope = build_envelope(200, "Tìm kiếm công việc thành công!", data, None, request.url.path)
    return JSONResponse(status_code=200, content=envelope)


@app.get("/tasks/analytics/dashboard")
def get_dashboard_analytics(request: Request):
    total_tasks, completed_tasks, completion_rate_percentage = calculate_team_metrics()
    data = {
        "total_tasks": total_tasks,
        "completed_tasks": completed_tasks,
        "completion_rate_percentage": completion_rate_percentage,
    }
    envelope = build_envelope(200, "Lấy số liệu thống kê hiệu suất nhóm thành công!", data, None, request.url.path)
    return JSONResponse(status_code=200, content=envelope)


@app.get("/tasks/{task_id}")
def get_task_detail(task_id: int, request: Request):
    task = find_task_by_id(task_id)
    if task is None:
        raise AppException(
            404,
            "Lỗi: Không tìm thấy ID công việc yêu cầu trong hệ thống!",
            "ERR-TASK-04",
            "Resource missing error: Target task entity parameter [task_id] can not be located within current active database scope.",
        )

    envelope = build_envelope(200, "Lấy thông tin công việc thành công!", to_public_response(task), None, request.url.path)
    return JSONResponse(status_code=200, content=envelope)


@app.put("/tasks/{task_id}")
def update_task(task_id: int, task_in: TaskUpdateSchema, request: Request):
    task = find_task_by_id(task_id)
    if task is None:
        raise AppException(
            404,
            "Lỗi: Không tìm thấy ID công việc yêu cầu trong hệ thống!",
            "ERR-TASK-04",
            "Resource missing error: Target task entity parameter [task_id] can not be located within current active database scope.",
        )

    if task_in.status not in ALLOWED_STATUSES:
        raise AppException(
            400,
            "Lỗi: Trạng thái công việc cập nhật không đúng quy định!",
            "ERR-TASK-03",
            f"Business logic error: Invalid task status value. Allowed enumerated selection list: {list(ALLOWED_STATUSES)}.",
        )

    task.update(
        {
            "title": task_in.title,
            "description": task_in.description,
            "assignee": task_in.assignee,
            "priority": task_in.priority,
            "status": task_in.status,
        }
    )

    envelope = build_envelope(200, "Cập nhật tiến độ công việc thành công!", to_public_response(task), None, request.url.path)
    return JSONResponse(status_code=200, content=envelope)


@app.delete("/tasks/{task_id}")
def delete_task(task_id: int):
    index = next((i for i, t in enumerate(tasks_db) if t["id"] == task_id), None)
    if index is None:
        raise AppException(
            404,
            "Lỗi: Không tìm thấy ID công việc yêu cầu trong hệ thống!",
            "ERR-TASK-04",
            "Resource missing error: Target task entity parameter [task_id] can not be located within current active database scope.",
        )

    tasks_db.pop(index)
    return Response(status_code=204)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)