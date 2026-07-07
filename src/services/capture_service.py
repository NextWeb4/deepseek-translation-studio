from __future__ import annotations

import re
from dataclasses import dataclass

from src.config.constants import ERROR_MARKERS
from src.database.repositories import CaptureVersionRepository
from src.models.history import CaptureVersion


@dataclass(frozen=True)
class CaptureDecision:
    saved: bool
    version: CaptureVersion | None
    contains_error_message: bool
    best_version: CaptureVersion | None


class CaptureService:
    def __init__(self, repository: CaptureVersionRepository) -> None:
        self.repository = repository
        self._last_text_by_task: dict[int, str] = {}
        self._best_version_by_task: dict[int, CaptureVersion | None] = {}
        self._max_valid_length_by_task: dict[int, int] = {}
        self._has_error_by_task: dict[int, bool] = {}

    def record_version(
        self,
        task_id: int,
        text: str,
        event_type: str = "snapshot_capture",
        force: bool = False,
    ) -> CaptureDecision:
        normalized = normalize_capture_text(text)
        contains_error = contains_error_message(normalized)
        if contains_error:
            event_type = "error_detected"
        if not normalized:
            return CaptureDecision(False, None, contains_error, self.best_version(task_id))

        if not force and self._last_text_by_task.get(task_id) == normalized:
            return CaptureDecision(
                False,
                None,
                contains_error,
                self.best_version(task_id),
            )

        self._last_text_by_task[task_id] = normalized
        version = self.repository.append(
            task_id=task_id,
            captured_text=normalized,
            contains_error_message=contains_error,
            event_type=event_type,
        )
        best_version = self._record_cached_version(version)
        return CaptureDecision(True, version, contains_error, best_version)

    def best_version(self, task_id: int) -> CaptureVersion | None:
        if task_id not in self._best_version_by_task:
            self._load_task_cache(task_id)
        return self._best_version_by_task.get(task_id)

    def final_text(self, task_id: int) -> str:
        return select_final_text(self.repository.list_by_task(task_id))

    def has_error_version(self, task_id: int) -> bool:
        if task_id not in self._has_error_by_task:
            self._load_task_cache(task_id)
        return self._has_error_by_task.get(task_id, False)

    def _load_task_cache(self, task_id: int) -> None:
        versions = self.repository.list_by_task(task_id)
        best = select_best_version(versions)
        self._best_version_by_task[task_id] = best
        self._max_valid_length_by_task[task_id] = max(
            (version.text_length for version in versions if not version.contains_error_message),
            default=0,
        )
        self._has_error_by_task[task_id] = any(
            version.contains_error_message for version in versions
        )

    def _record_cached_version(self, version: CaptureVersion) -> CaptureVersion | None:
        task_id = version.task_id
        if version.contains_error_message:
            self._has_error_by_task[task_id] = True
            self._best_version_by_task.setdefault(task_id, None)
            self._max_valid_length_by_task.setdefault(task_id, 0)
            return self._best_version_by_task.get(task_id)

        max_length = max(self._max_valid_length_by_task.get(task_id, 0), version.text_length)
        self._max_valid_length_by_task[task_id] = max_length
        if version.text_length >= max_length * 0.95:
            self._best_version_by_task[task_id] = version
        else:
            self._best_version_by_task.setdefault(task_id, None)
        self._has_error_by_task.setdefault(task_id, False)
        return self._best_version_by_task.get(task_id)


def normalize_capture_text(text: str) -> str:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t\f\v]+", " ", line).rstrip() for line in normalized.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def contains_error_message(text: str) -> bool:
    return any(marker in text for marker in ERROR_MARKERS)


def select_best_version(versions: list[CaptureVersion]) -> CaptureVersion | None:
    valid_versions = [version for version in versions if not version.contains_error_message]
    if not valid_versions:
        return None
    max_length = max(version.text_length for version in valid_versions)
    close_to_longest = [
        version for version in valid_versions if version.text_length >= max_length * 0.95
    ]
    return max(close_to_longest, key=lambda version: version.version_index)


def select_final_text(versions: list[CaptureVersion]) -> str:
    valid_versions = [version for version in versions if not version.contains_error_message]
    if not valid_versions:
        return ""

    best = select_best_version(valid_versions)
    if best is None:
        return ""

    # Most chat UIs keep continued output in the same answer bubble; in that case
    # the longest visible text is the complete result.
    if all(
        version.captured_text == best.captured_text
        or version.captured_text in best.captured_text
        for version in valid_versions
    ):
        return best.captured_text

    merged_parts: list[str] = []
    for version in valid_versions:
        text = version.captured_text
        if any(text in existing for existing in merged_parts):
            continue
        merged_parts = [existing for existing in merged_parts if existing not in text]
        if text not in "\n\n".join(merged_parts):
            merged_parts.append(text)
    return "\n\n".join(merged_parts).strip()
