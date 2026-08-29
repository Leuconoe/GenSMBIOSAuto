# Hallmark · pre-emit critique: P4 H5 E4 S5 R5 V4
# Hallmark · genre: modern-minimal · macrostructure: Workbench · theme: Cobalt
"""Tkinter workbench for interactive GenSMBIOS generation and verification."""

from __future__ import annotations

import argparse
import os
import queue
import re
import tempfile
import threading
import tkinter as tk
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO
from pathlib import Path
from tkinter import ttk

from PIL import Image, ImageTk, UnidentifiedImageError

from .checker import (
    DEFAULT_LOCAL_LLM_MODEL,
    LOCAL_LLM_API_KEY_ENV,
    LOCAL_LLM_PRESETS,
    AppleSerialChecker,
    CaptchaSolver,
    OpenAICompatibleCaptchaSolver,
)
from .cli import render_human
from .generator import MacSerialGenerator
from .models import (
    AcceptancePolicy,
    ConfigurationError,
    GenSmbiosAutoError,
    WorkflowResult,
)
from .workflow import AttemptEvent, find_acceptable_serial


COLORS = {
    "paper": "#F7F9FC",
    "surface": "#FBFCFE",
    "surface_alt": "#EEF2F8",
    "ink": "#172033",
    "muted": "#58657A",
    "rule": "#CBD4E1",
    "accent": "#245DDB",
    "accent_dark": "#1748B4",
    "accent_ink": "#F7FAFF",
    "error": "#B42318",
    "success": "#18794E",
    "log": "#182132",
    "log_ink": "#DCE5F2",
}
FONTS = {
    "display": "Bahnschrift",
    "body": "Segoe UI",
    "mono": "Cascadia Mono",
}
CAPTCHA_MAX_SOURCE_SIZE = (4096, 4096)
CAPTCHA_DISPLAY_SIZE = (560, 300)
CAPTCHA_MIN_DISPLAY_WIDTH = 280
CAPTCHA_SURFACE_MIN_HEIGHT = 470
CAPTCHA_MODES = {
    "manual": "수동 입력",
    "local-llm": "로컬 LLM (Ollama · LM Studio · Unsloth)",
}
CAPTCHA_MODE_BY_LABEL = {label: mode for mode, label in CAPTCHA_MODES.items()}
LLM_PRESET_LABELS = {key: label for key, (label, _url) in LOCAL_LLM_PRESETS.items()}
LLM_PRESET_BY_LABEL = {label: key for key, label in LLM_PRESET_LABELS.items()}
AUTO_CAPTCHA_MIN_CONFIDENCE = 0.25


class GuiCancelled(ConfigurationError):
    """Raised inside the worker when the user stops a GUI run."""


@dataclass(frozen=True)
class GuiSettings:
    model: str
    policy: AcceptancePolicy
    max_candidates: int
    checker_retries: int
    candidate_delay: float
    retry_delay: float
    captcha_delay: float
    timeout: float
    min_solve_time: float = 8.0
    captcha_mode: str = "manual"
    llm_url: str = ""
    llm_model: str = DEFAULT_LOCAL_LLM_MODEL
    llm_api_key: str = ""
    unattended: bool = False
    save_captchas: bool = False

    @classmethod
    def parse(
        cls,
        *,
        model: str,
        policy: str,
        max_candidates: str,
        checker_retries: str,
        candidate_delay: str,
        retry_delay: str,
        captcha_delay: str,
        timeout: str,
        captcha_mode: str = "manual",
        min_solve_time: str = "8",
        llm_url: str = "",
        llm_model: str = DEFAULT_LOCAL_LLM_MODEL,
        llm_api_key: str = "",
        unattended: bool = False,
        save_captchas: bool = False,
    ) -> GuiSettings:
        normalized_model = model.strip()
        if not normalized_model:
            raise ValueError("SMBIOS 모델을 입력하세요.")
        normalized_mode = CAPTCHA_MODE_BY_LABEL.get(captcha_mode, captcha_mode).strip()
        if normalized_mode not in CAPTCHA_MODES:
            raise ValueError("CAPTCHA 해결 방식을 선택하세요.")
        normalized_url = llm_url.strip().rstrip("/")
        normalized_llm_model = llm_model.strip()
        if normalized_mode == "local-llm":
            if not normalized_url:
                raise ValueError(
                    "로컬 LLM 서버 주소를 입력하세요 (예: http://localhost:11434/v1)."
                )
            if not normalized_url.startswith(("http://", "https://")):
                raise ValueError("로컬 LLM 서버 주소는 http:// 또는 https://로 시작해야 합니다.")
            if not normalized_llm_model:
                raise ValueError("로컬 LLM 모델 이름을 입력하세요.")
        try:
            parsed_max = int(max_candidates)
            parsed_retries = int(checker_retries)
            parsed_candidate = float(candidate_delay)
            parsed_retry = float(retry_delay)
            parsed_captcha = float(captcha_delay)
            parsed_timeout = float(timeout)
            parsed_min_solve = float(min_solve_time)
        except ValueError as exc:
            raise ValueError("횟수와 대기 시간에는 숫자를 입력하세요.") from exc
        if parsed_max < 0 or parsed_retries < 0:
            raise ValueError("후보 상한과 재시도 횟수는 0 이상이어야 합니다.")
        if min(parsed_candidate, parsed_retry, parsed_captcha, parsed_min_solve) < 0:
            raise ValueError("대기 시간은 0 이상이어야 합니다.")
        if parsed_timeout <= 0:
            raise ValueError("HTTP timeout은 0보다 커야 합니다.")
        return cls(
            normalized_model,
            AcceptancePolicy(policy),
            parsed_max,
            parsed_retries,
            parsed_candidate,
            parsed_retry,
            parsed_captcha,
            parsed_timeout,
            parsed_min_solve,
            normalized_mode,
            normalized_url,
            normalized_llm_model or DEFAULT_LOCAL_LLM_MODEL,
            llm_api_key.strip(),
            bool(unattended) and normalized_mode != "manual",
            bool(save_captchas),
        )

    def build_auto_solver(self) -> CaptchaSolver | None:
        """Return the automatic solver for this mode, or None for manual."""
        if self.captcha_mode == "local-llm":
            return OpenAICompatibleCaptchaSolver(
                base_url=self.llm_url, model=self.llm_model, api_key=self.llm_api_key
            )
        return None


@dataclass
class _PendingCaptcha:
    event: threading.Event
    answer: str | None = None
    error: str | None = None
    cancelled: bool = False


class CaptchaBridge:
    """Hand a CAPTCHA from a worker to the GUI and wait for one answer.

    When ``auto_solver`` is given it is tried first (a local vision
    model). A usable answer is reported through ``on_auto`` and returned
    without blocking; otherwise the CAPTCHA falls back to the human workbench
    and ``on_fallback`` receives the reason. With ``fallback_to_human=False``
    a failed auto attempt is returned as an empty answer so the checker moves
    on to the next CAPTCHA (and the workflow to the next serial) unattended.
    """

    def __init__(
        self,
        present: Callable[[bytes, Callable[[str], None]], None],
        *,
        auto_solver: CaptchaSolver | None = None,
        min_confidence: float = AUTO_CAPTCHA_MIN_CONFIDENCE,
        on_auto: Callable[[bytes, str], None] | None = None,
        on_fallback: Callable[[str], None] | None = None,
        fallback_to_human: bool = True,
    ) -> None:
        self.present = present
        self.fallback_to_human = fallback_to_human
        self.auto_solver = auto_solver
        self.min_confidence = min_confidence
        self.on_auto = on_auto
        self.on_fallback = on_fallback
        self._lock = threading.Lock()
        self._pending: _PendingCaptcha | None = None
        self._cancelled = threading.Event()

    def _try_auto(self, image: bytes) -> tuple[str, float] | None:
        if self.auto_solver is None:
            return None
        try:
            raw_answer, confidence = self.auto_solver.solve(image)
        except ConfigurationError:
            raise
        except Exception as exc:  # noqa: BLE001 - third-party solver boundary
            reason = f"자동 인식 실패 ({type(exc).__name__}: {exc})"
        else:
            answer = normalize_captcha_answer(raw_answer)
            if 4 <= len(answer) <= 12 and confidence >= self.min_confidence:
                if self.on_auto is not None:
                    self.on_auto(image, answer)
                return answer, float(confidence)
            reason = (
                "자동 인식 결과를 신뢰할 수 없습니다 "
                f"(답 {answer or '없음'}, 신뢰도 {confidence:.2f})"
            )
        if self.on_fallback is not None:
            self.on_fallback(reason)
        return None

    def solve(self, image: bytes) -> tuple[str, float]:
        if self._cancelled.is_set():
            raise GuiCancelled("사용자가 작업을 중단했습니다.")
        auto = self._try_auto(image)
        if self._cancelled.is_set():
            raise GuiCancelled("사용자가 작업을 중단했습니다.")
        if auto is not None:
            return auto
        if self.auto_solver is not None and not self.fallback_to_human:
            return "", 0.0
        pending = _PendingCaptcha(threading.Event())
        with self._lock:
            if self._pending is not None:
                raise RuntimeError("이미 처리 중인 CAPTCHA가 있습니다.")
            self._pending = pending

        def submit(answer: str) -> None:
            with self._lock:
                if self._pending is not pending or pending.cancelled:
                    return
                pending.answer = answer
                pending.event.set()

        try:
            self.present(image, submit)
            pending.event.wait()
            if pending.cancelled:
                raise GuiCancelled("사용자가 작업을 중단했습니다.")
            if pending.error is not None:
                raise ConfigurationError(pending.error)
            answer = normalize_captcha_answer(pending.answer or "")
            return answer, 1.0 if answer else 0.0
        finally:
            with self._lock:
                if self._pending is pending:
                    self._pending = None

    def cancel(self) -> None:
        self._cancelled.set()
        with self._lock:
            if self._pending is not None:
                self._pending.cancelled = True
                self._pending.event.set()

    def fail(self, message: str) -> None:
        with self._lock:
            if self._pending is not None:
                self._pending.error = message
                self._pending.event.set()


POLICY_HELP = {
    AcceptancePolicy.SAFE_UNUSED: (
        "구매일 미확정(Purchase Date not Validated) 응답만 수락합니다.\n"
        "Apple이 인식하지만 아직 등록되지 않은 번호입니다.\n"
        "같은 시리얼의 실기기가 나중에 활성화되면 문제가 생길 수 있습니다."
    ),
    AcceptancePolicy.INVALID_ONLY: (
        "Apple이 인식하지 않는(유효한 시리얼 입력 요청) 번호만 수락합니다.\n"
        "Dortania 가이드 1순위 권장 · 후보를 가장 빨리 찾고 장기적으로 안전합니다."
    ),
    AcceptancePolicy.PURCHASE_DATE: "safe-unused와 같은 판정의 명시적 별칭입니다.",
}
TOOLTIP_DELAY_MS = 450


class Tooltip:
    """Hover tooltip for a Tk widget. ``text`` may be a str or a callable."""

    def __init__(self, widget: tk.Widget, text: str | Callable[[], str]) -> None:
        self.widget = widget
        self.text = text
        self._after: str | None = None
        self._window: tk.Toplevel | None = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _schedule(self, _event: object = None) -> None:
        self._cancel()
        self._after = self.widget.after(TOOLTIP_DELAY_MS, self._show)

    def _cancel(self) -> None:
        if self._after is not None:
            self.widget.after_cancel(self._after)
            self._after = None

    def _show(self) -> None:
        self._after = None
        text = self.text() if callable(self.text) else self.text
        if not text or self._window is not None:
            return
        x = self.widget.winfo_rootx() + 12
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        window = tk.Toplevel(self.widget)
        window.wm_overrideredirect(True)
        window.wm_geometry(f"+{x}+{y}")
        tk.Label(
            window,
            text=text,
            justify="left",
            background=COLORS["log"],
            foreground=COLORS["log_ink"],
            padx=10,
            pady=7,
            font=(FONTS["body"], 9),
            wraplength=340,
        ).pack()
        self._window = window

    def _hide(self, _event: object = None) -> None:
        self._cancel()
        if self._window is not None:
            self._window.destroy()
            self._window = None


def format_gui_result(result: WorkflowResult) -> str:
    return render_human(result)


def format_gui_attempt(event: AttemptEvent, *, duplicate: bool = False) -> str:
    duplicate_label = " · 중복 후보" if duplicate else ""
    return (
        f"[후보 {event.candidate_attempt}/검증 {event.check_attempt}] "
        f"{event.smbios.system_serial} · "
        f"{event.result.status.value} · {event.result.message}"
        f"{duplicate_label}"
    )


def normalize_captcha_answer(value: str) -> str:
    """Keep ASCII letters/digits only and normalize letters to uppercase."""

    return re.sub(r"[^A-Za-z0-9]", "", value).upper()


def prepare_captcha_image(image: bytes) -> Image.Image:
    """Decode external CAPTCHA bytes and return a bounded Tk-ready image."""

    if not image:
        raise ValueError("CAPTCHA 이미지 데이터가 비어 있습니다.")
    try:
        with Image.open(BytesIO(image)) as source:
            width, height = source.size
            if width <= 0 or height <= 0:
                raise ValueError("CAPTCHA 이미지 크기가 올바르지 않습니다.")
            if (
                width > CAPTCHA_MAX_SOURCE_SIZE[0]
                or height > CAPTCHA_MAX_SOURCE_SIZE[1]
            ):
                raise ValueError(
                    "CAPTCHA 이미지가 허용 크기(4096×4096)를 초과합니다."
                )
            prepared = source.convert("RGBA")
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
        raise ValueError(
            "지원하지 않거나 손상된 CAPTCHA 이미지입니다."
        ) from exc

    if prepared.width < CAPTCHA_MIN_DISPLAY_WIDTH:
        factor = min(
            3,
            max(
                1,
                (CAPTCHA_MIN_DISPLAY_WIDTH + prepared.width - 1)
                // prepared.width,
            ),
        )
        prepared = prepared.resize(
            (prepared.width * factor, prepared.height * factor),
            Image.Resampling.LANCZOS,
        )
    prepared.thumbnail(CAPTCHA_DISPLAY_SIZE, Image.Resampling.LANCZOS)
    return prepared


def save_gui_result(
    result: WorkflowResult,
    *,
    output_dir: Path | None = None,
    created_at: datetime | None = None,
) -> Path:
    """Atomically persist one successful GUI result and return its path."""

    destination = output_dir or Path.cwd() / "results"
    destination.mkdir(parents=True, exist_ok=True)
    timestamp = (created_at or datetime.now()).strftime("%Y%m%d-%H%M%S-%f")
    model = re.sub(r"[^A-Za-z0-9._-]+", "-", result.smbios.product_name).strip("-")
    stem = f"{model or 'SMBIOS'}-{timestamp}"
    target = destination / f"{stem}.txt"
    sequence = 2
    while target.exists():
        target = destination / f"{stem}-{sequence}.txt"
        sequence += 1

    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{stem}-", suffix=".tmp", dir=destination
    )
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(f"{format_gui_result(result)}\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_path, target)
    except BaseException:
        temporary_path.unlink(missing_ok=True)
        raise
    return target.resolve()


class GenSmbiosAutoApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("GenSMBIOS Auto")
        self.root.geometry("1060x940")
        self.root.minsize(880, 720)
        self.root.configure(background=COLORS["paper"])

        self._ui_queue: queue.Queue[Callable[[], None]] = queue.Queue()
        self._closed = False
        self._stop_event = threading.Event()
        self._bridge: CaptchaBridge | None = None
        self._captcha_submit: Callable[[str], None] | None = None
        self._captcha_photo: ImageTk.PhotoImage | None = None
        self._captcha_fallback_reason: str | None = None
        self._normalizing_captcha = False
        self._seen_serials: set[str] = set()
        self._result_text = ""
        self._settings_widgets: list[tk.Widget] = []

        self._configure_style()
        self._build_variables()
        self._build_layout()
        self._set_running(False)
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        self.root.after(40, self._drain_ui_queue)

    def _configure_style(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        self.root.option_add("*Font", (FONTS["body"], 10))
        style.configure("TFrame", background=COLORS["paper"])
        style.configure("Surface.TFrame", background=COLORS["surface"])
        style.configure(
            "Title.TLabel",
            background=COLORS["paper"],
            foreground=COLORS["ink"],
            font=(FONTS["display"], 22, "bold"),
        )
        style.configure(
            "Subtitle.TLabel",
            background=COLORS["paper"],
            foreground=COLORS["muted"],
        )
        style.configure(
            "PanelTitle.TLabel",
            background=COLORS["surface"],
            foreground=COLORS["ink"],
            font=(FONTS["display"], 12, "bold"),
        )
        style.configure(
            "Panel.TLabel",
            background=COLORS["surface"],
            foreground=COLORS["ink"],
        )
        style.configure(
            "Muted.Panel.TLabel",
            background=COLORS["surface"],
            foreground=COLORS["muted"],
        )
        style.configure(
            "Status.TLabel",
            background=COLORS["surface_alt"],
            foreground=COLORS["ink"],
            padding=(10, 6),
            font=(FONTS["mono"], 9),
        )
        style.configure(
            "Accent.TButton",
            background=COLORS["accent"],
            foreground=COLORS["accent_ink"],
            bordercolor=COLORS["accent"],
            padding=(14, 10),
            font=(FONTS["body"], 10, "bold"),
        )
        style.map(
            "Accent.TButton",
            background=[("active", COLORS["accent_dark"]), ("disabled", COLORS["rule"])],
            foreground=[("disabled", COLORS["muted"])],
        )
        style.configure("TButton", padding=(12, 9))
        style.configure("TEntry", padding=(8, 7), fieldbackground=COLORS["surface"])
        style.configure("TCombobox", padding=(8, 7), fieldbackground=COLORS["surface"])
        style.configure(
            "TLabelframe",
            background=COLORS["surface"],
            bordercolor=COLORS["rule"],
            relief="solid",
        )
        style.configure(
            "TLabelframe.Label",
            background=COLORS["surface"],
            foreground=COLORS["ink"],
            font=(FONTS["body"], 10, "bold"),
        )

    def _build_variables(self) -> None:
        self.model_var = tk.StringVar(value="iMac19,1")
        self.policy_var = tk.StringVar(value=AcceptancePolicy.SAFE_UNUSED.value)
        self.max_candidates_var = tk.StringVar(value="0")
        self.checker_retries_var = tk.StringVar(value="3")
        self.candidate_delay_var = tk.StringVar(value="10")
        self.retry_delay_var = tk.StringVar(value="30")
        self.captcha_delay_var = tk.StringVar(value="5")
        self.timeout_var = tk.StringVar(value="10")
        self.min_solve_var = tk.StringVar(value="8")
        self.captcha_mode_var = tk.StringVar(value=CAPTCHA_MODES["manual"])
        self.skip_on_failure_var = tk.BooleanVar(value=False)
        self.save_captchas_var = tk.BooleanVar(value=False)
        self.llm_preset_var = tk.StringVar(value=LLM_PRESET_LABELS["ollama"])
        self.llm_url_var = tk.StringVar(value=LOCAL_LLM_PRESETS["ollama"][1])
        self.llm_model_var = tk.StringVar(value=DEFAULT_LOCAL_LLM_MODEL)
        self.llm_api_key_var = tk.StringVar(
            value=os.environ.get(LOCAL_LLM_API_KEY_ENV, "")
        )
        self.captcha_answer_var = tk.StringVar()
        self.captcha_answer_var.trace_add("write", self._normalize_captcha_entry)
        self.status_var = tk.StringVar(value="대기 중")
        self.captcha_helper_var = tk.StringVar(
            value="대기 중"
        )

    def _build_layout(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)

        header = ttk.Frame(self.root, padding=(28, 22, 28, 14))
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)
        ttk.Label(header, text="GenSMBIOS Auto", style="Title.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        header_tools = ttk.Frame(header)
        header_tools.grid(row=0, column=1, rowspan=2, sticky="e")
        ttk.Label(
            header_tools, textvariable=self.status_var, style="Status.TLabel"
        ).grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        self.start_button = ttk.Button(
            header_tools,
            text="검사 시작",
            style="Accent.TButton",
            command=self._start,
        )
        self.start_button.grid(row=1, column=0, sticky="ew", padx=(0, 4))
        self.stop_button = ttk.Button(header_tools, text="중단", command=self._stop)
        self.stop_button.grid(row=1, column=1, sticky="ew", padx=(4, 0))

        body = ttk.Frame(self.root, padding=(28, 0, 28, 6))
        body.grid(row=1, column=0, sticky="nsew")
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        settings = ttk.LabelFrame(body, text="실행 설정", padding=(8, 8, 0, 8))
        settings.grid(row=0, column=0, sticky="nsw", padx=(0, 16))
        settings.rowconfigure(0, weight=1)
        self.settings_canvas = tk.Canvas(
            settings, highlightthickness=0, borderwidth=0, background=COLORS["paper"]
        )
        self.settings_canvas.grid(row=0, column=0, sticky="ns")
        settings_scroll = ttk.Scrollbar(
            settings, orient="vertical", command=self.settings_canvas.yview
        )
        settings_scroll.grid(row=0, column=1, sticky="ns")
        self.settings_canvas.configure(yscrollcommand=settings_scroll.set)
        settings_inner = ttk.Frame(self.settings_canvas, padding=(4, 2, 10, 6))
        settings_inner.columnconfigure(0, weight=1)
        self.settings_canvas.create_window((0, 0), window=settings_inner, anchor="nw")
        settings_inner.bind("<Configure>", self._on_settings_resize)
        self.settings_canvas.bind(
            "<Enter>",
            lambda _event: self.settings_canvas.bind_all(
                "<MouseWheel>", self._scroll_settings
            ),
        )
        self.settings_canvas.bind(
            "<Leave>", lambda _event: self.settings_canvas.unbind_all("<MouseWheel>")
        )
        self._build_settings(settings_inner)

        workbench = ttk.Frame(body, style="Surface.TFrame", padding=18)
        workbench.grid(row=0, column=1, sticky="nsew")
        workbench.columnconfigure(0, weight=1)
        workbench.rowconfigure(1, weight=4, minsize=CAPTCHA_SURFACE_MIN_HEIGHT)
        workbench.rowconfigure(3, weight=2)
        self._build_workbench(workbench)

        log_frame = ttk.Frame(self.root, style="Surface.TFrame", padding=(28, 12, 28, 20))
        log_frame.grid(row=2, column=0, sticky="ew")
        log_frame.columnconfigure(0, weight=1)
        ttk.Label(log_frame, text="진행 로그", style="PanelTitle.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 7)
        )
        self.clear_log_button = ttk.Button(
            log_frame, text="로그 지우기", command=self._clear_log
        )
        self.clear_log_button.grid(row=0, column=1, sticky="e", pady=(0, 7))
        Tooltip(self.clear_log_button, "화면의 진행 로그만 비웁니다. 저장된 결과 파일은 그대로입니다.")
        self.log_text = tk.Text(
            log_frame,
            height=4,
            background=COLORS["log"],
            foreground=COLORS["log_ink"],
            insertbackground=COLORS["log_ink"],
            relief="flat",
            padx=12,
            pady=10,
            font=(FONTS["mono"], 9),
            state="disabled",
            wrap="word",
        )
        self.log_text.grid(row=1, column=0, sticky="ew")

    def _on_settings_resize(self, _event: object = None) -> None:
        """Keep the settings canvas as wide as its content and scrollable."""
        canvas = self.settings_canvas
        canvas.configure(scrollregion=canvas.bbox("all"))
        width = canvas.bbox("all")[2] if canvas.bbox("all") else 0
        if width and int(canvas.cget("width")) != width:
            canvas.configure(width=width)

    def _scroll_settings(self, event: tk.Event) -> None:
        if self._closed:
            return
        canvas = self.settings_canvas
        _first, last = canvas.yview()
        _top, _left, _right, bottom = canvas.bbox("all") or (0, 0, 0, 0)
        if bottom <= canvas.winfo_height() and last >= 1.0:
            return
        canvas.yview_scroll(int(-event.delta / 120), "units")

    def _build_settings(self, parent: ttk.Frame) -> None:
        ttk.Label(parent, text="SMBIOS 모델", style="Panel.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 5)
        )
        model_entry = ttk.Entry(parent, textvariable=self.model_var, width=27)
        model_entry.grid(row=1, column=0, sticky="ew")
        self._settings_widgets.append(model_entry)
        Tooltip(model_entry, "macserial이 지원하는 SMBIOS 이름 (예: iMac19,1, iMacPro1,1, MacPro7,1)")

        ttk.Label(parent, text="수락 정책", style="Panel.TLabel").grid(
            row=2, column=0, sticky="w", pady=(10, 5)
        )
        policy_combo = ttk.Combobox(
            parent,
            textvariable=self.policy_var,
            values=tuple(policy.value for policy in AcceptancePolicy),
            state="readonly",
            width=25,
        )
        policy_combo.grid(row=3, column=0, sticky="ew")
        self._settings_widgets.append(policy_combo)
        Tooltip(policy_combo, self._policy_help)

        limits = ttk.Frame(parent, style="Surface.TFrame")
        limits.grid(row=4, column=0, sticky="ew", pady=(10, 0))
        limits.columnconfigure((0, 1), weight=1)
        for column, (label, variable, help_text) in enumerate(
            (
                (
                    "후보 상한",
                    self.max_candidates_var,
                    "생성할 시리얼 후보의 최대 개수. 0이면 정책을 만족할 때까지 무제한.",
                ),
                (
                    "검증 재시도",
                    self.checker_retries_var,
                    "같은 후보를 일시 오류(CAPTCHA 실패·rate limit·서비스 오류) 뒤에 다시 검사하는 횟수.",
                ),
            )
        ):
            ttk.Label(limits, text=label, style="Panel.TLabel").grid(
                row=0, column=column, sticky="w", padx=(0, 8), pady=(0, 4)
            )
            entry = ttk.Entry(limits, textvariable=variable, width=9)
            entry.grid(row=1, column=column, sticky="ew", padx=(0, 8))
            self._settings_widgets.append(entry)
            Tooltip(entry, help_text)

        delays = ttk.LabelFrame(parent, text="대기 시간 (초)", padding=6)
        delays.grid(row=5, column=0, sticky="ew", pady=(12, 0))
        delays.columnconfigure((0, 1, 2, 3, 4), weight=1)
        delay_fields = (
            ("새 후보", self.candidate_delay_var, "탈락한 후보에서 다음 후보로 넘어가기 전 대기."),
            (
                "오류",
                self.retry_delay_var,
                "같은 후보 재검사 전 대기. 시도마다 2배(최대 180초).\n"
                "짧으면 Apple 요청 제한에 걸립니다.",
            ),
            (
                "CAPTCHA",
                self.captcha_delay_var,
                "인식 실패·오답 뒤 새 CAPTCHA를 요청하기 전 대기. 시도마다 증가(최대 60초).\n"
                "별도로 10분당 CAPTCHA 8회 예산과 요청 간 2초 간격이 항상 적용되어 IP 차단을 예방합니다.",
            ),
            (
                "제출 전",
                self.min_solve_var,
                "CAPTCHA 수신 후 답을 보내기까지 최소 시간.\n"
                "Apple은 약 6초 이내 제출을 자동화로 보고 정답이어도 거부합니다. 8 미만 비권장.",
            ),
            ("HTTP", self.timeout_var, "Apple 요청 하나의 응답 대기 한도."),
        )
        for column, (label, variable, help_text) in enumerate(delay_fields):
            ttk.Label(delays, text=label, style="Panel.TLabel").grid(
                row=0, column=column, sticky="w", padx=(0, 5), pady=(0, 4)
            )
            entry = ttk.Entry(delays, textvariable=variable, width=5)
            entry.grid(
                row=1,
                column=column,
                sticky="ew",
                padx=(0, 5),
            )
            self._settings_widgets.append(entry)
            Tooltip(entry, help_text)

        solver_frame = ttk.LabelFrame(parent, text="CAPTCHA 해결", padding=6)
        solver_frame.grid(row=6, column=0, sticky="ew", pady=(12, 0))
        solver_frame.columnconfigure(0, weight=1)
        self.captcha_mode_combo = ttk.Combobox(
            solver_frame,
            textvariable=self.captcha_mode_var,
            values=tuple(CAPTCHA_MODES.values()),
            state="readonly",
            width=25,
        )
        self.captcha_mode_combo.grid(row=0, column=0, sticky="ew")
        self.captcha_mode_combo.bind(
            "<<ComboboxSelected>>", lambda _event: self._sync_llm_fields()
        )
        self._settings_widgets.append(self.captcha_mode_combo)
        Tooltip(
            self.captcha_mode_combo,
            "수동 입력: CAPTCHA를 작업대에 띄우고 사람이 답합니다.\n"
            "로컬 LLM: Ollama·LM Studio·Unsloth Studio 등 OpenAI 호환 비전 모델이 읽습니다. "
            "이미지는 PC 밖으로 나가지 않습니다.",
        )
        self.skip_on_failure_check = ttk.Checkbutton(
            solver_frame, text="무인 모드", variable=self.skip_on_failure_var
        )
        self.skip_on_failure_check.grid(row=1, column=0, sticky="w", pady=(6, 0))
        self._settings_widgets.append(self.skip_on_failure_check)
        Tooltip(
            self.skip_on_failure_check,
            "꺼짐: 자동 인식이 실패하면 수동 입력으로 전환합니다.\n"
            "켜짐: 사람에게 묻지 않고 계속 진행합니다 — CAPTCHA 3회 실패 시 같은 시리얼 재검사, "
            "재시도를 넘기면 180초 대기 후 다음 시리얼. 어떤 일시 오류에도 중단하지 않습니다.\n"
            "Apple 차단(403)·요청 제한(429)이 감지되면 5→10→20→30분 대기 후 자동으로 재시도합니다.",
        )
        self.save_captchas_check = ttk.Checkbutton(
            solver_frame, text="CAPTCHA 이미지 저장", variable=self.save_captchas_var
        )
        self.save_captchas_check.grid(row=12, column=0, sticky="w", pady=(10, 0))
        self._settings_widgets.append(self.save_captchas_check)
        Tooltip(
            self.save_captchas_check,
            "results/captcha/<시각>_<제출한 답>_<pass|rejected|skipped>.png 로 저장합니다. "
            "LLM 오독을 눈으로 확인할 때 켜세요.",
        )

        ttk.Label(solver_frame, text="로컬 LLM 서버", style="Panel.TLabel").grid(
            row=3, column=0, sticky="w", pady=(10, 4)
        )
        self.llm_preset_combo = ttk.Combobox(
            solver_frame,
            textvariable=self.llm_preset_var,
            values=tuple(LLM_PRESET_LABELS.values()),
            state="readonly",
            width=25,
        )
        self.llm_preset_combo.grid(row=4, column=0, sticky="ew")
        self.llm_preset_combo.bind(
            "<<ComboboxSelected>>", lambda _event: self._apply_llm_preset()
        )
        self._settings_widgets.append(self.llm_preset_combo)
        Tooltip(
            self.llm_preset_combo,
            "서버를 고르면 Base URL이 채워집니다.\n"
            "Ollama :11434 · LM Studio :1234 · Unsloth Studio :8888(API 키 필요) · 직접 입력",
        )
        ttk.Label(solver_frame, text="Base URL", style="Panel.TLabel").grid(
            row=5, column=0, sticky="w", pady=(8, 4)
        )
        self.llm_url_entry = ttk.Entry(solver_frame, textvariable=self.llm_url_var, width=27)
        self.llm_url_entry.grid(row=6, column=0, sticky="ew")
        self._settings_widgets.append(self.llm_url_entry)
        Tooltip(
            self.llm_url_entry,
            "OpenAI 호환 API 루트(…/v1). 이 뒤에 /chat/completions 를 붙여 호출합니다.",
        )
        ttk.Label(solver_frame, text="비전 모델", style="Panel.TLabel").grid(
            row=7, column=0, sticky="w", pady=(8, 4)
        )
        self.llm_model_entry = ttk.Entry(
            solver_frame, textvariable=self.llm_model_var, width=27
        )
        self.llm_model_entry.grid(row=8, column=0, sticky="ew")
        self._settings_widgets.append(self.llm_model_entry)
        Tooltip(
            self.llm_model_entry,
            "서버에 로드된 비전 모델 ID. 이미지 입력을 지원해야 합니다.\n"
            "Ollama: qwen2.5vl:7b · Unsloth/LM Studio: /v1/models 에 표시되는 이름",
        )
        ttk.Label(solver_frame, text="API 키 (선택)", style="Panel.TLabel").grid(
            row=9, column=0, sticky="w", pady=(8, 4)
        )
        self.llm_api_key_entry = ttk.Entry(
            solver_frame, textvariable=self.llm_api_key_var, show="\u2022", width=27
        )
        self.llm_api_key_entry.grid(row=10, column=0, sticky="ew")
        self._settings_widgets.append(self.llm_api_key_entry)
        Tooltip(
            self.llm_api_key_entry,
            "서버가 인증을 요구할 때만 입력. 저장되지 않으며 LOCAL_LLM_API_KEY 환경 변수로 미리 채워집니다.",
        )
        self._sync_llm_fields()

    def _policy_help(self) -> str:
        try:
            policy = AcceptancePolicy(self.policy_var.get())
        except ValueError:
            return ""
        return POLICY_HELP.get(policy, "")

    def _apply_llm_preset(self) -> None:
        key = LLM_PRESET_BY_LABEL.get(self.llm_preset_var.get(), "custom")
        _label, url = LOCAL_LLM_PRESETS[key]
        if url:
            self.llm_url_var.set(url)
        self.llm_url_entry.focus_set()

    def _sync_llm_fields(self) -> None:
        if not hasattr(self, "llm_url_entry"):
            return
        mode = CAPTCHA_MODE_BY_LABEL.get(self.captcha_mode_var.get(), "manual")
        enabled = mode == "local-llm"
        if enabled and not self.llm_url_var.get().strip():
            key = LLM_PRESET_BY_LABEL.get(self.llm_preset_var.get(), "ollama")
            self.llm_url_var.set(LOCAL_LLM_PRESETS[key][1] or LOCAL_LLM_PRESETS["ollama"][1])
        self.skip_on_failure_check.configure(
            state="normal" if mode != "manual" else "disabled"
        )
        self.llm_preset_combo.configure(state="readonly" if enabled else "disabled")
        for entry in (self.llm_url_entry, self.llm_model_entry, self.llm_api_key_entry):
            entry.configure(state="normal" if enabled else "disabled")
    def _build_workbench(self, parent: ttk.Frame) -> None:
        ttk.Label(parent, text="CAPTCHA 작업대", style="PanelTitle.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        captcha_surface = tk.Frame(
            parent,
            background=COLORS["surface_alt"],
            highlightbackground=COLORS["rule"],
            highlightthickness=1,
        )
        captcha_surface.grid(row=1, column=0, sticky="nsew", pady=(9, 16))
        captcha_surface.columnconfigure(0, weight=1)
        captcha_surface.rowconfigure(0, weight=1)
        self.captcha_image = tk.Label(
            captcha_surface,
            text="CAPTCHA 대기 중",
            background=COLORS["surface_alt"],
            foreground=COLORS["muted"],
            font=(FONTS["display"], 13, "bold"),
        )
        self.captcha_image.grid(row=0, column=0, sticky="nsew", padx=18, pady=18)
        answer_row = ttk.Frame(captcha_surface, style="Surface.TFrame", padding=12)
        answer_row.grid(row=1, column=0, sticky="ew")
        answer_row.columnconfigure(0, weight=1)
        self.captcha_entry = ttk.Entry(
            answer_row,
            textvariable=self.captcha_answer_var,
            font=(FONTS["mono"], 14),
        )
        self.captcha_entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.captcha_entry.bind("<Return>", lambda _event: self._submit_captcha())
        self.captcha_button = ttk.Button(
            answer_row,
            text="답 제출",
            style="Accent.TButton",
            command=self._submit_captcha,
        )
        self.captcha_button.grid(row=0, column=1)
        Tooltip(
            self.captcha_entry,
            "영문·숫자만 입력됩니다(대소문자 무관). Enter로 제출.",
        )
        ttk.Label(
            answer_row,
            textvariable=self.captcha_helper_var,
            style="Muted.Panel.TLabel",
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(7, 0))

        result_head = ttk.Frame(parent, style="Surface.TFrame")
        result_head.grid(row=2, column=0, sticky="ew")
        result_head.columnconfigure(0, weight=1)
        ttk.Label(result_head, text="선택된 SMBIOS", style="PanelTitle.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        self.copy_button = ttk.Button(
            result_head, text="전체 결과 복사", command=self._copy_result
        )
        self.copy_button.grid(row=0, column=1, sticky="e")
        Tooltip(self.copy_button, "선택된 SMBIOS 전체를 클립보드로 복사합니다. results/ 폴더에도 자동 저장됩니다.")
        self.result_text = tk.Text(
            parent,
            height=10,
            background=COLORS["surface"],
            foreground=COLORS["ink"],
            relief="flat",
            highlightbackground=COLORS["rule"],
            highlightthickness=1,
            padx=12,
            pady=10,
            font=(FONTS["mono"], 10),
            state="disabled",
            wrap="none",
        )
        self.result_text.grid(row=3, column=0, sticky="nsew", pady=(9, 0))

    def _read_settings(self) -> GuiSettings:
        return GuiSettings.parse(
            model=self.model_var.get(),
            policy=self.policy_var.get(),
            max_candidates=self.max_candidates_var.get(),
            checker_retries=self.checker_retries_var.get(),
            candidate_delay=self.candidate_delay_var.get(),
            retry_delay=self.retry_delay_var.get(),
            captcha_delay=self.captcha_delay_var.get(),
            timeout=self.timeout_var.get(),
            captcha_mode=self.captcha_mode_var.get(),
            min_solve_time=self.min_solve_var.get(),
            llm_url=self.llm_url_var.get(),
            llm_model=self.llm_model_var.get(),
            llm_api_key=self.llm_api_key_var.get(),
            unattended=self.skip_on_failure_var.get(),
            save_captchas=self.save_captchas_var.get(),
        )

    def _start(self) -> None:
        try:
            settings = self._read_settings()
        except (ValueError, KeyError) as exc:
            self._set_status(f"입력 오류 · {exc}", error=True)
            return
        self._stop_event = threading.Event()
        self._bridge = CaptchaBridge(
            self._present_captcha,
            auto_solver=settings.build_auto_solver(),
            on_auto=self._present_auto_captcha,
            on_fallback=self._note_captcha_fallback,
            fallback_to_human=not settings.unattended,
        )
        self._seen_serials.clear()
        self._clear_result()
        self._clear_captcha()
        self._append_log(
            f"{settings.model} · {settings.policy.value} 정책으로 검사를 시작합니다."
        )
        if settings.captcha_mode != "manual":
            detail = (
                f" · {settings.llm_url} · 모델 {settings.llm_model}"
                if settings.captcha_mode == "local-llm"
                else ""
            )
            self._append_log(
                f"CAPTCHA 자동 인식: {CAPTCHA_MODES[settings.captcha_mode]}{detail}"
            )
            if settings.unattended:
                self._append_log(
                    "무인 모드 · 일시 오류 시 같은 시리얼 재검사 후 180초 대기, 중단하지 않습니다."
                )
            if settings.save_captchas:
                self._append_log("CAPTCHA 이미지를 results/captcha/ 에 저장합니다.")
        self._set_running(True)
        self._set_status("실행 중 · 후보를 생성하고 있습니다.")
        threading.Thread(
            target=self._run_workflow,
            args=(settings,),
            name="gensmbios-auto-worker",
            daemon=True,
        ).start()

    def _run_workflow(self, settings: GuiSettings) -> None:
        try:
            generator = MacSerialGenerator()
            checker = AppleSerialChecker(
                solver=self._bridge,
                timeout=settings.timeout,
                captcha_delay=settings.captcha_delay,
                min_solve_seconds=settings.min_solve_time,
                sleep=self._interruptible_sleep,
                log=self._log_from_worker,
                capture_dir=(Path.cwd() / "results" / "captcha") if settings.save_captchas else None,
            )
            result = find_acceptable_serial(
                generator=generator,
                checker=checker,
                model=settings.model,
                policy=settings.policy,
                max_candidates=settings.max_candidates,
                checker_retries=settings.checker_retries,
                unattended=settings.unattended,
                candidate_delay=settings.candidate_delay,
                retry_delay=settings.retry_delay,
                sleep=self._interruptible_sleep,
                on_attempt=self._on_attempt,
            )
        except GuiCancelled:
            self._post_ui(self._finish_cancelled)
        except (GenSmbiosAutoError, ValueError) as exc:
            self._post_ui(lambda exc=exc: self._finish_error(str(exc)))
        except Exception as exc:  # noqa: BLE001 - GUI worker boundary
            message = f"예상하지 못한 오류: {type(exc).__name__}: {exc}"
            self._post_ui(lambda message=message: self._finish_error(message))
        else:
            try:
                saved_path = save_gui_result(result)
            except OSError as exc:
                save_error = f"{type(exc).__name__}: {exc}"
                self._post_ui(
                    lambda result=result, save_error=save_error: self._finish_success(
                        result, save_error=save_error
                    )
                )
            else:
                self._post_ui(
                    lambda result=result, saved_path=saved_path: self._finish_success(
                        result, saved_path=saved_path
                    )
                )

    def _log_from_worker(self, message: str) -> None:
        self._post_ui(lambda message=message: self._append_log(f"  · {message}"))

    def _interruptible_sleep(self, seconds: float) -> None:
        if self._stop_event.wait(seconds):
            raise GuiCancelled("사용자가 작업을 중단했습니다.")

    def _on_attempt(self, event: AttemptEvent) -> None:
        if self._stop_event.is_set():
            raise GuiCancelled("사용자가 작업을 중단했습니다.")
        serial = event.smbios.system_serial
        duplicate = serial in self._seen_serials
        self._seen_serials.add(serial)
        message = format_gui_attempt(event, duplicate=duplicate)
        self._post_ui(lambda message=message: self._append_log(message))

    def _present_captcha(
        self, image: bytes, submit: Callable[[str], None]
    ) -> None:
        self._post_ui(lambda: self._show_captcha(image, submit))

    def _present_auto_captcha(self, image: bytes, answer: str) -> None:
        self._post_ui(lambda: self._show_auto_captcha(image, answer))

    def _note_captcha_fallback(self, reason: str) -> None:
        def apply() -> None:
            self._captcha_fallback_reason = reason
            if self._bridge is not None and not self._bridge.fallback_to_human:
                self._append_log(f"{reason} · 다음 CAPTCHA를 요청합니다.")
            else:
                self._append_log(f"{reason} · 수동 입력으로 전환합니다.")

        self._post_ui(apply)

    def _render_captcha_image(self, image: bytes) -> bool:
        try:
            prepared = prepare_captcha_image(image)
            photo = ImageTk.PhotoImage(prepared, master=self.root)
        except (ValueError, tk.TclError) as exc:
            if self._bridge is not None:
                self._bridge.fail(f"CAPTCHA 이미지를 표시하지 못했습니다: {exc}")
            return False
        self._captcha_photo = photo
        self.captcha_image.configure(image=photo, text="")
        return True

    def _show_auto_captcha(self, image: bytes, answer: str) -> None:
        self._captcha_submit = None
        if not self._render_captcha_image(image):
            return
        self.captcha_entry.configure(state="normal")
        self.captcha_answer_var.set(answer)
        self.captcha_entry.configure(state="disabled")
        self.captcha_button.configure(state="disabled")
        self.captcha_helper_var.set(
            f"자동 인식 답 {answer} · Apple 응답을 확인하고 있습니다."
        )
        self._set_status("실행 중 · CAPTCHA를 자동으로 인식했습니다.")
        self._append_log(f"CAPTCHA 자동 인식: {answer}")

    def _show_captcha(self, image: bytes, submit: Callable[[str], None]) -> None:
        if not self._render_captcha_image(image):
            return
        self._captcha_submit = submit
        self.captcha_entry.configure(state="normal")
        self.captcha_button.configure(state="normal")
        self.captcha_answer_var.set("")
        reason, self._captcha_fallback_reason = self._captcha_fallback_reason, None
        if reason:
            self.captcha_helper_var.set(f"{reason} · 직접 입력하세요.")
        else:
            self.captcha_helper_var.set("답을 입력하고 Enter")
        self._set_status("사람 확인 필요 · CAPTCHA 답을 입력하세요.")
        self.root.lift()
        self.captcha_entry.focus_set()

    def _submit_captcha(self) -> None:
        if self._captcha_submit is None:
            return
        answer = normalize_captcha_answer(self.captcha_answer_var.get())
        if not 4 <= len(answer) <= 12:
            self.captcha_helper_var.set(
                "입력 오류 · CAPTCHA는 영문·숫자 4–12자로 입력하세요."
            )
            self.captcha_entry.focus_set()
            return
        submit, self._captcha_submit = self._captcha_submit, None
        self.captcha_entry.configure(state="disabled")
        self.captcha_button.configure(state="disabled")
        self.captcha_helper_var.set("답을 확인하고 있습니다.")
        self._set_status("실행 중 · Apple 응답을 확인하고 있습니다.")
        submit(answer)

    def _normalize_captcha_entry(self, *_trace_args: str) -> None:
        if self._normalizing_captcha:
            return
        current = self.captcha_answer_var.get()
        normalized = normalize_captcha_answer(current)
        if current == normalized:
            return
        self._normalizing_captcha = True
        try:
            self.captcha_answer_var.set(normalized)
        finally:
            self._normalizing_captcha = False

    def _stop(self) -> None:
        self._stop_event.set()
        if self._bridge is not None:
            self._bridge.cancel()
        self.stop_button.configure(state="disabled")
        self.captcha_entry.configure(state="disabled")
        self.captcha_button.configure(state="disabled")
        self._set_status("중단 중 · 현재 요청이 끝나기를 기다립니다.")

    def _finish_success(
        self,
        result: WorkflowResult,
        *,
        saved_path: Path | None = None,
        save_error: str | None = None,
    ) -> None:
        self._result_text = format_gui_result(result)
        self.result_text.configure(state="normal")
        self.result_text.delete("1.0", tk.END)
        self.result_text.insert("1.0", self._result_text)
        self.result_text.configure(state="disabled")
        self._append_log("정책을 만족하는 SMBIOS를 찾았습니다.")
        if saved_path is not None:
            self._append_log(f"결과를 자동 저장했습니다: {saved_path}")
            self._set_status(f"완료 · 자동 저장됨: {saved_path}", success=True)
        else:
            detail = save_error or "알 수 없는 저장 오류"
            self._append_log(f"자동 저장 실패 · {detail}")
            self._set_status(
                "완료(저장 실패) · 결과를 복사한 뒤 저장 권한을 확인하세요.",
                error=True,
            )
        self._clear_captcha()
        self._set_running(False, has_result=True)

    def _finish_error(self, message: str) -> None:
        self._append_log(f"오류 · {message}")
        self._set_status(f"오류 · {message}", error=True)
        self._clear_captcha()
        self._set_running(False)

    def _finish_cancelled(self) -> None:
        self._append_log("사용자가 작업을 중단했습니다.")
        self._set_status("중단됨 · 설정을 바꾸고 다시 시작할 수 있습니다.")
        self._clear_captcha()
        self._set_running(False)

    def _set_running(self, running: bool, *, has_result: bool = False) -> None:
        for widget in self._settings_widgets:
            if isinstance(widget, ttk.Combobox):
                widget.configure(state="disabled" if running else "readonly")
            else:
                widget.configure(state="disabled" if running else "normal")
        self.start_button.configure(state="disabled" if running else "normal")
        self.stop_button.configure(state="normal" if running else "disabled")
        if not running:
            self.captcha_entry.configure(state="disabled")
            self.captcha_button.configure(state="disabled")
            self._sync_llm_fields()
        self.copy_button.configure(state="normal" if has_result else "disabled")

    def _set_status(
        self, message: str, *, error: bool = False, success: bool = False
    ) -> None:
        self.status_var.set(message)
        color = COLORS["error"] if error else COLORS["success"] if success else COLORS["ink"]
        ttk.Style(self.root).configure("Status.TLabel", foreground=color)

    def _clear_captcha(self) -> None:
        self._captcha_submit = None
        self._captcha_photo = None
        self._captcha_fallback_reason = None
        if hasattr(self, "captcha_image"):
            self.captcha_image.configure(image="", text="CAPTCHA 대기 중")
            self.captcha_entry.configure(state="disabled")
            self.captcha_answer_var.set("")
            self.captcha_button.configure(state="disabled")
            self.captcha_helper_var.set("대기 중")

    def _clear_result(self) -> None:
        self._result_text = ""
        self.result_text.configure(state="normal")
        self.result_text.delete("1.0", tk.END)
        self.result_text.configure(state="disabled")
        self.copy_button.configure(state="disabled")

    def _copy_result(self) -> None:
        if not self._result_text:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(self._result_text)
        self.copy_button.configure(text="복사됨")
        self.root.after(2500, lambda: self.copy_button.configure(text="전체 결과 복사"))

    def _clear_log(self) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", tk.END)
        self.log_text.configure(state="disabled")

    def _append_log(self, message: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert(tk.END, f"{message}\n")
        self.log_text.see(tk.END)
        self.log_text.configure(state="disabled")

    def _post_ui(self, callback: Callable[[], None]) -> None:
        if not self._closed:
            self._ui_queue.put(callback)

    def _drain_ui_queue(self) -> None:
        if self._closed:
            return
        try:
            while True:
                self._ui_queue.get_nowait()()
        except queue.Empty:
            pass
        self.root.after(40, self._drain_ui_queue)

    def _close(self) -> None:
        self._closed = True
        self._stop_event.set()
        if self._bridge is not None:
            self._bridge.cancel()
        self.root.destroy()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="gensmbios-auto-gui")
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="창을 구성한 뒤 바로 종료하는 설치 확인 모드",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    root = tk.Tk()
    if args.smoke:
        root.withdraw()
    app = GenSmbiosAutoApp(root)
    if args.smoke:
        sample = BytesIO()
        Image.new("RGB", (560, 300), "white").save(sample, format="JPEG")
        app._show_captcha(sample.getvalue(), lambda answer: None)
        app.captcha_answer_var.set("a-1한")
        root.update_idletasks()
        if app._captcha_photo is None or (
            app.captcha_image.winfo_reqheight() < app._captcha_photo.height()
        ):
            raise RuntimeError("CAPTCHA viewport smoke failed")
        if app.captcha_answer_var.get() != "A1":
            raise RuntimeError("CAPTCHA input normalization smoke failed")
        print("gensmbios-auto-gui smoke ok")
        root.destroy()
        return
    root.mainloop()


if __name__ == "__main__":
    main()
