from __future__ import annotations

import os
import sys
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Callable

from . import audio, info, paste, polish, store, personalization_ui
from .app import AppState, PHASES
from .hotkeys import label as hotkey_label
from . import hud as wave


def _noactivate(win: tk.Toplevel) -> None:
    if sys.platform != "win32":
        return
    import ctypes

    win.update_idletasks()
    hwnd = int(win.winfo_id())
    user32 = ctypes.windll.user32
    style = user32.GetWindowLongW(hwnd, -20)
    user32.SetWindowLongW(hwnd, -20, style | 0x08000000 | 0x00000080 | 0x00000008)


def bind_scrolling(window: tk.Toplevel, canvas: tk.Canvas) -> Callable[[], None]:
    """Scope wheel events to this settings window, including child controls."""
    tag = f"IptaWheel{window}"
    remainder = 0

    def wheel(event):
        nonlocal remainder
        if getattr(event, "num", None) in (4, 5):
            steps = 1 if event.num == 4 else -1
        elif sys.platform == "darwin":
            steps = int(event.delta)
        else:
            remainder += int(event.delta)
            steps = int(remainder / 120)
            remainder -= steps * 120
        if steps:
            canvas.yview_scroll(-steps * 3, "units")
        return "break"

    for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
        window.bind_class(tag, sequence, wheel)

    def tag_children(widget):
        tags = widget.bindtags()
        if tag not in tags:
            widget.bindtags((tag, *tags))
        for child in widget.winfo_children():
            tag_children(child)

    def cleanup(event):
        if event.widget == window:
            for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                window.unbind_class(tag, sequence)

    window.bind("<Destroy>", cleanup, add="+")
    tag_children(window)
    return lambda: tag_children(window)


class IptaApp:
    def __init__(self, state: AppState):
        self.state = state
        self.root = tk.Tk()
        self.root.title(info.LABEL)
        self.root.geometry("380x650")
        self.root.minsize(340, 560)
        self.settings: tk.Toplevel | None = None
        self.hud: tk.Toplevel | None = None
        self.welcome: tk.Toplevel | None = None
        self.personal_window: tk.Toplevel | None = None
        state.on_change = self.refresh
        self._apply_icon()
        self._build_main()
        self._remember_own_hwnds()
        self.refresh()
        self.root.after(400, self._poll_foreign)
        if not store.load().get("windows_guide_seen"):
            self.root.after(100, self.open_start_guide)

    def _apply_icon(self) -> None:
        path = info.icon_path()
        if not path.is_file():
            return
        try:
            self.root.iconbitmap(default=str(path))
        except tk.TclError:
            pass

    def _build_main(self) -> None:
        pad = {"padx": 16, "pady": 4}
        ttk.Label(self.root, text=info.LABEL, font=("Segoe UI", 18, "bold")).pack(anchor="w", padx=16, pady=(16, 4))
        ttk.Label(
            self.root,
            text="받아적기는 이 컴퓨터에서만 합니다. 다듬기는 선택입니다. 그록·커서·클로드를 쓰려면 그 프로그램을 이 컴퓨터에 두고 본인 계정으로 로그인하세요.",
            wraplength=340,
        ).pack(anchor="w", **pad)
        self.toggle_btn = ttk.Button(self.root, text="녹음", command=self.state.toggle)
        self.toggle_btn.pack(fill="x", padx=16, pady=8)
        self.status = ttk.Label(self.root, text="", wraplength=340, font=("Segoe UI", 11, "bold"))
        self.status.pack(anchor="w", **pad)
        self.note = ttk.Label(self.root, text="", wraplength=340)
        self.note.pack(anchor="w", **pad)
        self.err = ttk.Label(self.root, text="", wraplength=340, foreground="#b00020")
        self.err.pack(anchor="w", **pad)
        self.model_box = ttk.Frame(self.root)
        self.model_box.pack(fill="x", padx=16, pady=4)
        self.model_progress = ttk.Progressbar(self.model_box, maximum=1.0, mode="determinate")
        self.model_progress.pack(fill="x", pady=4)
        self.model_btn = ttk.Button(self.model_box, text=info.DOWNLOAD_BUTTON, command=self.state.download_model)
        self.model_btn.pack(anchor="w")
        ttk.Label(self.root, text="결과", font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=16, pady=(12, 0))
        self.result = tk.Text(self.root, height=8, wrap="word")
        self.result.pack(fill="both", expand=True, padx=16, pady=8)
        btns = ttk.Frame(self.root)
        btns.pack(fill="x", padx=16, pady=(0, 16))
        ttk.Button(btns, text="시작 안내", command=self.open_start_guide).pack(side="left", padx=(0, 8))
        ttk.Button(btns, text="복사", command=lambda: paste.copy_text(self.state.transcript) if self.state.transcript else None).pack(side="left", padx=(0, 8))
        ttk.Button(btns, text="설정", command=self.open_settings).pack(side="left")
        ttk.Button(btns, text="숨기기", command=self.hide).pack(side="left", padx=8)

    def open_start_guide(self) -> None:
        if self.welcome and self.welcome.winfo_exists():
            self.welcome.lift()
            return
        win = tk.Toplevel(self.root)
        self.welcome = win
        win.title("입타 Windows 시작 안내")
        win.resizable(False, False)
        ttk.Label(win, text="처음 사용하시나요?", font=("Segoe UI", 14, "bold")).pack(anchor="w", padx=20, pady=(20, 8))
        for text in (
            "Windows 10/11 x64용입니다. 이 EXE에는 코드 서명이 없어 Windows가 ‘확인되지 않은 게시자’ 또는 SmartScreen 경고를 표시할 수 있습니다.",
            "배포처는 github.com/ssamssae/ipta입니다. 받은 파일의 SHA-256을 배포 파일과 비교하세요. 실행 전 차단 안내는 함께 제공되는 Windows-start-guide.html 또는 Windows README에서 볼 수 있습니다.",
            "SmartScreen에서 출처를 확인하고 신뢰하는 경우에만 ‘추가 정보 → 실행’을 선택하세요. 실행 선택지가 없거나 Smart App Control·조직 정책이 차단하면 관리자에게 문의하세요.",
            f"첫 사용에는 인터넷 연결과 모델 {info.MODEL_SIZE_LONG}의 저장 공간이 필요합니다. ‘지금 받기’에서 진행률을 확인하고 실패하면 ‘다시 받기’를 누르세요.",
            "모델 준비 후 받아 적기는 오프라인으로 작동합니다. 온라인 제공자의 다듬기 기능은 별도로 인터넷 연결이 필요합니다.",
        ):
            ttk.Label(win, text=text, wraplength=400).pack(anchor="w", padx=20, pady=6)

        def acknowledge() -> None:
            try:
                data = store.load()
                data["windows_guide_seen"] = True
                store.save(data)
            except OSError:
                messagebox.showerror("입타", "설정을 저장하지 못했습니다. 폴더 권한과 저장 공간을 확인해 주세요.", parent=win)
                return
            win.destroy()

        ttk.Button(win, text="확인 · 시작하기", command=acknowledge).pack(anchor="e", padx=20, pady=16)
        self._remember_own_hwnds()

    def hide(self) -> None:
        self.root.withdraw()

    def show(self) -> None:
        self.root.deiconify()
        self.root.lift()

    def open_settings(self) -> None:
        if self.settings and self.settings.winfo_exists():
            self.settings.lift()
            return
        self.state.refresh_mic()
        win = tk.Toplevel(self.root)
        win.title("설정")
        width = min(560, max(320, win.winfo_screenwidth() - 80))
        height = min(840, max(320, win.winfo_screenheight() - 100))
        win.geometry(f"{width}x{height}")
        win.minsize(min(420, width), min(360, height))
        self.settings = win
        canvas = tk.Canvas(win, highlightthickness=0, yscrollincrement=20)
        scroll = ttk.Scrollbar(win, orient="vertical", command=canvas.yview)
        frame = ttk.Frame(canvas)
        frame.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        content = canvas.create_window((0, 0), window=frame, anchor="nw")
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(content, width=event.width))
        canvas.configure(yscrollcommand=scroll.set)
        canvas.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        ttk.Label(frame, text="설정", font=("Segoe UI", 14, "bold")).pack(anchor="w", padx=12, pady=8)
        ttk.Button(frame, text="개인 사전·앱별 말투·기록·음성 편집", command=self.open_personalization).pack(anchor="w", padx=12, pady=8)
        self._status_box(frame)
        self._mic_box(frame)
        self._polish_box(frame)
        self._hotkey_box(frame)
        ttk.Button(frame, text="오픈소스 고지 보기", command=self.open_notices).pack(anchor="w", padx=12, pady=(8, 0))
        ttk.Button(frame, text="닫기", command=win.destroy).pack(anchor="e", padx=12, pady=12)
        self._tag_settings_scroll = bind_scrolling(win, canvas)

    def open_notices(self) -> None:
        try:
            os.startfile(info.export_notices())
        except OSError:
            messagebox.showerror(info.LABEL, "고지 글을 열지 못했습니다. github.com/ssamssae/ipta의 THIRD_PARTY_NOTICES.md에서 볼 수 있습니다.", parent=self.settings)

    def open_personalization(self) -> None:
        if self.personal_window and self.personal_window.winfo_exists():
            self.personal_window.lift()
        else:
            self.personal_window = personalization_ui.open_window(self.root, self.state)
        self._remember_own_hwnds()

    def _status_box(self, parent: tk.Widget) -> None:
        box = ttk.LabelFrame(parent, text="지금 상태")
        box.pack(fill="x", padx=12, pady=6)
        self.settings_phase = ttk.Label(box, text="")
        self.settings_phase.pack(anchor="w", padx=8, pady=4)
        ttk.Label(box, text=f"기록 파일: {info.log_path()}", wraplength=360).pack(anchor="w", padx=8, pady=4)

    def _mic_box(self, parent: tk.Widget) -> None:
        box = ttk.LabelFrame(parent, text="마이크")
        box.pack(fill="x", padx=12, pady=6)
        self.mic_box = ttk.Combobox(box, state="readonly")
        self.mic_box.pack(fill="x", padx=8, pady=(8, 4))
        self.mic_box.bind("<<ComboboxSelected>>", lambda _event: self._pick_mic())
        self.mic_label = ttk.Label(box, text="", wraplength=360)
        self.mic_label.pack(anchor="w", padx=8, pady=4)
        self._sync_mic_box()

    def _pick_mic(self) -> None:
        row = self.mic_box.current()
        if not self.state.recording and row <= len(self.mic_choices):   # 그 아래는 기억한 마이크가 뽑혀 있다는 줄이다. 그대로 둔다.
            self.state.set_mic(self.mic_choices[row - 1] if row else None)

    def _sync_mic_box(self) -> None:
        state = self.state
        self.mic_choices = audio.choices(state.devices)
        rows, row = ["윈도 기본 마이크", *(choice.label for choice in self.mic_choices)], 0
        if state.selected_device_name:
            found = audio.find_mic(state.devices, state.selected_device_name, state.selected_device_api, state.selected_device_nth)
            row = next((i for i, choice in enumerate(self.mic_choices, 1) if found in choice.mics), len(rows))
            if row == len(rows):
                rows.append(f"{state.selected_device_name} · 지금 꽂혀 있지 않음")
        if list(self.mic_box["values"]) != rows:
            self.mic_box.configure(values=rows)
        if self.mic_box.current() != row or self.mic_box.get() != rows[row]:
            self.mic_box.current(row)
        self.mic_box.configure(state="disabled" if state.recording else "readonly")
        self.mic_label.configure(text=self._mic_line())

    def _mic_line(self) -> str:
        if not self.state.mic_name:
            return "마이크를 찾지 못했습니다. 윈도우 설정의 소리 → 입력을 확인하세요."
        return self.state.mic_note or f"지금 쓰는 마이크: {self.state.mic_name}"

    def _polish_box(self, parent: tk.Widget) -> None:
        box = ttk.LabelFrame(parent, text="말한 글 다듬기")
        box.pack(fill="x", padx=12, pady=6)
        ttk.Label(box, text=polish.OUTSIDE_BRAIN_GUIDE, wraplength=360).pack(anchor="w", padx=8, pady=6)
        self.polish_var = tk.BooleanVar(value=self.state.polish_enabled)
        ttk.Checkbutton(
            box,
            text="말한 글을 다듬어 넣기",
            variable=self.polish_var,
            command=lambda: self.state.set_polish_enabled(self.polish_var.get()),
        ).pack(anchor="w", padx=8)
        ttk.Label(box, text="어디서").pack(anchor="w", padx=8, pady=(8, 0))
        self.tier_var = tk.StringVar(value=self.state.polish_plan.tier)
        for value, title in polish.TIER_TITLES.items():
            ttk.Radiobutton(
                box,
                text=title,
                value=value,
                variable=self.tier_var,
                command=lambda v=value: self.state.set_polish_tier(v),
            ).pack(anchor="w", padx=16)
        ttk.Label(box, text="어디 모델").pack(anchor="w", padx=8, pady=(8, 0))
        self.provider_var = tk.StringVar(value=self.state.polish_plan.provider)
        self.provider_frame = ttk.Frame(box)
        self.provider_frame.pack(anchor="w", padx=8)
        self.provider_hint = ttk.Label(box, text="", wraplength=360)
        self.provider_hint.pack(anchor="w", padx=8, pady=4)
        self.oauth_label = ttk.Label(box, text="", wraplength=360)
        self.oauth_label.pack(anchor="w", padx=8)
        ttk.Button(box, text="로그인", command=self._login).pack(anchor="w", padx=8, pady=4)
        ttk.Button(box, text="키를 직접 넣을게요", command=lambda: self.state.set_auth_mode("key")).pack(anchor="w", padx=8)
        self.redraw_providers()

    def _login(self) -> None:
        note = self.state.begin_oauth_login()
        messagebox.showinfo(info.LABEL, note)

    def _hotkey_box(self, parent: tk.Widget) -> None:
        box = ttk.LabelFrame(parent, text="단축키")
        box.pack(fill="x", padx=12, pady=6)
        self.hotkey_label = ttk.Label(box, text="", wraplength=360)
        self.hotkey_label.pack(anchor="w", padx=8, pady=6)
        ttk.Label(box, text="기본은 Alt+D 시작/정지, Alt+Shift+C 취소입니다.").pack(anchor="w", padx=8, pady=4)

    def redraw_providers(self) -> None:
        for child in self.provider_frame.winfo_children():
            child.destroy()
        visible = polish.visible_providers(self.state.polish_plan.tier, polish.local_studio_installed())
        if not visible:
            ttk.Label(self.provider_frame, text="이 컴퓨터에 로컬 모델이 없습니다. 받아 적기만 쓰거나 바깥 머리를 고르세요.").pack(anchor="w")
            return
        for provider in visible:
            ttk.Radiobutton(
                self.provider_frame,
                text=polish.title(provider),
                value=provider,
                variable=self.provider_var,
                command=lambda p=provider: self.state.set_polish_provider(p),
            ).pack(anchor="w")

    def refresh(self) -> None:
        try:
            self.root.after(0, self._refresh_now)
        except tk.TclError:
            pass

    def _remember_own_hwnds(self) -> None:
        hwnds: list[int] = []
        for win in (self.root, self.settings, self.hud, self.welcome, self.personal_window):
            if win is None:
                continue
            try:
                if win.winfo_exists():
                    hwnds.append(int(win.winfo_id()))
            except tk.TclError:
                pass
        self.state.own_hwnds = tuple(hwnds)

    def _poll_foreign(self) -> None:
        if self.state.phase == "idle":
            foreign = paste.lock_target(self.state.own_hwnds)
            if foreign:
                self.state.last_foreign_hwnd = foreign
                if paste.is_cursor_window(foreign):
                    self.state.last_cursor_hwnd = foreign
        try:
            self.root.after(150, self._poll_foreign)
        except tk.TclError:
            pass

    def _refresh_now(self) -> None:
        self._remember_own_hwnds()
        self.toggle_btn.configure(text="정지" if self.state.recording else "녹음")
        self.status.configure(text=self.state.status_line)
        self.note.configure(text="\n".join(filter(None, (self.state.download_note, self._mic_line(), self.state.last_paste_note))))
        self.err.configure(text=self.state.last_error)
        downloading = self.state.phase == "downloading" or self.state.download_active
        self.model_progress.configure(value=self.state.download_progress)
        self.model_btn.configure(
            text="준비 중…" if downloading else ("다시 받기" if self.state.download_failed else info.DOWNLOAD_BUTTON),
            state="disabled" if downloading else "normal",
        )
        if self.state.cohere_ready:
            self.model_box.pack_forget()
        elif not self.model_box.winfo_manager():
            self.model_box.pack(fill="x", padx=16, pady=4, before=self.result)
        self.toggle_btn.configure(state="disabled" if self.state.phase in ("downloading", "transcribing", "polishing") or not self.state.model_ready else "normal")
        busy = self.state.phase in ("downloading", "recording", "transcribing", "polishing")
        if not busy:
            self.result.delete("1.0", "end")
            self.result.insert("1.0", self.state.transcript or "아직 없습니다")
        self.sync_hud()
        if self.settings and self.settings.winfo_exists():
            self.settings_phase.configure(text=f"지금 하는 일: {PHASES.get(self.state.phase, self.state.phase)}")
            self._sync_mic_box()
            self.provider_hint.configure(text=polish.HINTS.get(self.state.polish_plan.provider, ""))
            self.oauth_label.configure(text=self.state.oauth_note)
            self.hotkey_label.configure(
                text=f"{hotkey_label(self.state.toggle_hotkey)} 시작/정지 · {hotkey_label(self.state.cancel_hotkey)} 취소"
            )
            self.redraw_providers()
            self._tag_settings_scroll()

    def _build_hud(self) -> tk.Toplevel:
        hud = tk.Toplevel(self.root)
        hud.overrideredirect(True)
        hud.attributes("-topmost", True)
        hud.configure(bg=wave.CLEAR)
        try:
            hud.attributes("-alpha", 0.94)
            hud.attributes("-transparentcolor", wave.CLEAR)
        except tk.TclError:
            pass
        self.hud_levels = [0.0] * wave.HUD_BARS
        self.hud_canvas = tk.Canvas(hud, width=wave.HUD_WIDTH, height=wave.HUD_HEIGHT, bg=wave.CLEAR, highlightthickness=0)
        self.hud_canvas.pack()
        self.hud_canvas.tag_bind(
            "stop", "<Button-1>",
            lambda _event: self.state.stop_and_transcribe() if self.state.recording else self.state.cancel(),
        )
        hud.update_idletasks()
        screen = (0, 0, int(hud.winfo_screenwidth()), int(hud.winfo_screenheight()))
        hud.geometry(wave.hud_geometry(wave.cursor_work_area() or screen))
        _noactivate(hud)
        if self.state.locked_hwnd:
            paste.activate_hwnd(self.state.locked_hwnd)
        return hud

    def sync_hud(self) -> None:
        show = self.state.phase in ("recording", "transcribing", "polishing")
        alive = bool(self.hud and self.hud.winfo_exists())
        if show and not alive:
            self.hud = self._build_hud()
            self._remember_own_hwnds()
            self._flow_hud(self.hud)
        elif alive and not show:
            self.hud.destroy()
            self.hud = None

    def _flow_hud(self, hud: tk.Toplevel) -> None:
        """표시가 떠 있는 동안 물결을 한 칸씩 흘린다."""
        if self.hud is not hud or not hud.winfo_exists():
            return
        wave.push_level(self.hud_levels, self.state.level if self.state.recording else 0)
        wave.draw_hud(self.hud_canvas, self.state.phase, self.state.elapsed, self.hud_levels, self.state.mic_note)
        hud.after(wave.HUD_STEP_MS, self._flow_hud, hud)

    def run(self) -> None:
        self.root.mainloop()


def launch(on_ready: Callable[[IptaApp], None] | None = None) -> None:
    state = AppState()
    state.load_settings()
    app = IptaApp(state)
    if on_ready:
        on_ready(app)
    app.run()
