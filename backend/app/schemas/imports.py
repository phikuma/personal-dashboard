from app.schemas.common import Output


class ImportedList(Output):
    name: str
    tasks: int
    created: bool


class DidaImportResult(Output):
    """What a Dida / TickTick CSV import did (or, on a dry run, would do)."""

    dry_run: bool
    tasks: int
    skipped: int
    open: int
    done: int
    wont_do: int
    subtasks: int
    notes: int
    lists: list[ImportedList]
    new_sections: int
    new_tags: list[str]
    reminders: int
    repeats: int
    attachments: int
    warnings: list[str]
