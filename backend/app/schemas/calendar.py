from app.schemas.common import Output
from app.schemas.tasks import TaskOut


class CalendarEntry(Output):
    task: TaskOut
    projected: bool
