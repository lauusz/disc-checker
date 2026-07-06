from __future__ import annotations

import datetime as dt
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

from PIL import Image, ImageOps, ImageTk

from scanner.excel_writer import export_disc_workbook
from scanner.image_scanner import QuestionScan, ScanResult, scan_disc_image
from scanner.mapping import blank_answer_payload


APP_DIR = Path(__file__).resolve().parent


def resource_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    return APP_DIR.parent


def output_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return APP_DIR.parent


PROJECT_ROOT = output_root()
TEMPLATE_PATH = resource_root() / "DISC.xlsx"
OUTPUT_DIR = PROJECT_ROOT / "outputs" / "desktop"
SUPPORTED_IMAGES = (".jpg", ".jpeg", ".png", ".heic")
MIN_ZOOM = 25
MAX_ZOOM = 300
INPUT_PREVIEW_SIZE = (270, 540)
INDONESIAN_MONTHS = (
    "JANUARI",
    "FEBRUARI",
    "MARET",
    "APRIL",
    "MEI",
    "JUNI",
    "JULI",
    "AGUSTUS",
    "SEPTEMBER",
    "OKTOBER",
    "NOVEMBER",
    "DESEMBER",
)


def participant_payload(name: str, age: str, gender: str, test_date: str) -> dict[str, str]:
    return {
        "name": name.strip(),
        "age": age.strip(),
        "gender": gender.strip(),
        "test_date": test_date.strip(),
    }


def answer_payload_from_values(values: dict[int, dict[str, Any]]) -> dict[int, dict[str, int | None]]:
    answers = blank_answer_payload()
    for question in range(1, 25):
        kinds = values.get(question, {})
        answers[question]["P"] = _option_value(kinds.get("P"))
        answers[question]["K"] = _option_value(kinds.get("K"))
    return answers


def fit_image_size(image_size: tuple[int, int], box_size: tuple[int, int]) -> tuple[int, int]:
    width, height = image_size
    box_width, box_height = box_size
    scale = min(box_width / max(width, 1), box_height / max(height, 1))
    return max(1, round(width * scale)), max(1, round(height * scale))


def clamp_zoom(value: int) -> int:
    return max(MIN_ZOOM, min(MAX_ZOOM, int(value)))


def zoom_image_size(image_size: tuple[int, int], zoom_percent: int) -> tuple[int, int]:
    width, height = image_size
    scale = clamp_zoom(zoom_percent) / 100
    return max(1, round(width * scale)), max(1, round(height * scale))


def fit_zoom_percent(image_size: tuple[int, int], box_size: tuple[int, int]) -> int:
    width, _ = image_size
    fitted_width, _ = fit_image_size(image_size, box_size)
    return clamp_zoom(round((fitted_width / max(width, 1)) * 100))


def answer_grid_position(question: int) -> tuple[int, int]:
    block = (question - 1) // 8
    row = ((question - 1) % 8) + 1
    return row, block * 5


def question_rows(questions: list[QuestionScan]) -> list[dict[str, Any]]:
    by_number = {item.question: item for item in questions}
    rows = []
    for question in range(1, 25):
        item = by_number.get(question)
        rows.append(
            {
                "question": question,
                "p_option": item.p_option if item else None,
                "k_option": item.k_option if item else None,
                "status": item.status if item else "review",
            }
        )
    return rows


def default_test_date() -> str:
    today = dt.date.today()
    return f"{today.day} {INDONESIAN_MONTHS[today.month - 1]} {today.year}"


def _option_value(value: Any) -> int | None:
    if hasattr(value, "get"):
        value = value.get()
    try:
        option = int(value)
    except (TypeError, ValueError):
        return None
    return option if 1 <= option <= 4 else None


class DiscCheckerApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("DISC Checker")
        self.root.geometry("1360x780")
        self.root.minsize(1180, 650)

        self.photo_path: Path | None = None
        self.scan_result: ScanResult | None = None
        self.input_preview: ImageTk.PhotoImage | None = None
        self.result_preview: ImageTk.PhotoImage | None = None
        self.result_image_base: Image.Image | None = None
        self.result_canvas_image: int | None = None
        self.answer_vars: dict[int, dict[str, tk.StringVar]] = {}

        self.name_var = tk.StringVar()
        self.age_var = tk.StringVar()
        self.gender_var = tk.StringVar()
        self.date_var = tk.StringVar(value=default_test_date())
        self.status_var = tk.StringVar(value="Pilih foto lembar DISC untuk mulai.")
        self.zoom_var = tk.IntVar(value=100)

        self._build_ui()

    def _build_ui(self) -> None:
        self.root.columnconfigure(0, weight=0)
        self.root.columnconfigure(1, weight=1)
        self.root.rowconfigure(0, weight=1)

        left = ttk.Frame(self.root, padding=14)
        left.grid(row=0, column=0, sticky="nsew")
        left.columnconfigure(0, weight=1)

        right = ttk.Frame(self.root, padding=(0, 14, 14, 14))
        right.grid(row=0, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)
        right.columnconfigure(1, weight=0, minsize=520)
        right.rowconfigure(0, weight=1)

        self._build_participant_panel(left)
        self._build_input_panel(left)
        self._build_result_panel(right)
        self._build_answer_panel(right)
        self._build_footer(right)

    def _build_participant_panel(self, parent: ttk.Frame) -> None:
        frame = ttk.LabelFrame(parent, text="Data peserta", padding=12)
        frame.grid(row=0, column=0, sticky="ew")
        frame.columnconfigure(1, weight=1)

        fields = (
            ("Nama", self.name_var, None),
            ("Usia", self.age_var, None),
            ("Jenis kelamin", self.gender_var, ("", "Perempuan", "Laki-laki")),
            ("Tanggal tes", self.date_var, None),
        )
        for row, (label, variable, values) in enumerate(fields):
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", pady=4)
            if values is None:
                widget = ttk.Entry(frame, textvariable=variable)
            else:
                widget = ttk.Combobox(frame, textvariable=variable, values=values, state="readonly")
            widget.grid(row=row, column=1, sticky="ew", padx=(10, 0), pady=4)

    def _build_input_panel(self, parent: ttk.Frame) -> None:
        frame = ttk.LabelFrame(parent, text="Foto", padding=12)
        frame.grid(row=1, column=0, sticky="nsew", pady=(12, 0))
        parent.rowconfigure(1, weight=1)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(2, weight=1)

        ttk.Button(frame, text="Pilih Foto", command=self.choose_photo).grid(row=0, column=0, sticky="ew")
        self.photo_label = ttk.Label(frame, text="Belum ada foto", foreground="#65717f")
        self.photo_label.grid(row=1, column=0, sticky="ew", pady=(8, 8))
        self.input_image_label = ttk.Label(frame, text="Preview foto", anchor="center", relief="solid")
        self.input_image_label.grid(row=2, column=0, sticky="nsew")

        self.scan_button = ttk.Button(frame, text="Scan Foto", command=self.scan_photo, state="disabled")
        self.scan_button.grid(row=3, column=0, sticky="ew", pady=(10, 0))

    def _build_result_panel(self, parent: ttk.Frame) -> None:
        frame = ttk.LabelFrame(parent, text="Preview hasil scan", padding=12)
        frame.grid(row=0, column=0, sticky="nsew")
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)

        toolbar = ttk.Frame(frame)
        toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        toolbar.columnconfigure(5, weight=1)
        ttk.Button(toolbar, text="Fit", command=self.fit_result_image).grid(row=0, column=0, padx=(0, 6))
        ttk.Button(toolbar, text="-", width=3, command=lambda: self.zoom_result(-25)).grid(row=0, column=1, padx=(0, 4))
        ttk.Button(toolbar, text="+", width=3, command=lambda: self.zoom_result(25)).grid(row=0, column=2, padx=(0, 8))
        ttk.Label(toolbar, textvariable=self.zoom_var, width=4, anchor="e").grid(row=0, column=3)
        ttk.Label(toolbar, text="%").grid(row=0, column=4, padx=(2, 12))
        self.warning_label = ttk.Label(toolbar, text="", foreground="#8a5a00")
        self.warning_label.grid(row=0, column=5, sticky="w")

        viewer = ttk.Frame(frame)
        viewer.grid(row=1, column=0, sticky="nsew")
        viewer.columnconfigure(0, weight=1)
        viewer.rowconfigure(0, weight=1)
        self.result_canvas = tk.Canvas(viewer, background="#f4f4f4", highlightthickness=1, highlightbackground="#a8a8a8")
        y_scroll = ttk.Scrollbar(viewer, orient="vertical", command=self.result_canvas.yview)
        x_scroll = ttk.Scrollbar(viewer, orient="horizontal", command=self.result_canvas.xview)
        self.result_canvas.configure(yscrollcommand=y_scroll.set, xscrollcommand=x_scroll.set)
        self.result_canvas.grid(row=0, column=0, sticky="nsew")
        y_scroll.grid(row=0, column=1, sticky="ns")
        x_scroll.grid(row=1, column=0, sticky="ew")
        self._clear_result_preview()

    def _build_answer_panel(self, parent: ttk.Frame) -> None:
        outer = ttk.LabelFrame(parent, text="Review jawaban", padding=12)
        outer.grid(row=0, column=1, sticky="nsew", padx=(12, 0))
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(0, weight=1)

        canvas = tk.Canvas(outer, highlightthickness=0)
        scrollbar = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        self.answer_frame = ttk.Frame(canvas)
        self.answer_frame.bind("<Configure>", lambda _: canvas.configure(scrollregion=canvas.bbox("all")))
        answer_window = canvas.create_window((0, 0), window=self.answer_frame, anchor="nw")
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(answer_window, width=event.width))
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")

        self._render_empty_answers()

    def _build_footer(self, parent: ttk.Frame) -> None:
        footer = ttk.Frame(parent)
        footer.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(12, 0))
        footer.columnconfigure(0, weight=1)

        ttk.Label(footer, textvariable=self.status_var).grid(row=0, column=0, sticky="w")
        self.export_button = ttk.Button(footer, text="Export Excel", command=self.export_excel, state="disabled")
        self.export_button.grid(row=0, column=1, sticky="e")

    def choose_photo(self) -> None:
        path = filedialog.askopenfilename(
            title="Pilih foto lembar DISC",
            filetypes=[
                ("Image files", "*.jpg *.jpeg *.png *.heic"),
                ("All files", "*.*"),
            ],
        )
        if not path:
            return
        self.photo_path = Path(path)
        self.scan_result = None
        self.export_button.configure(state="disabled")
        self.photo_label.configure(text=self.photo_path.name)
        self.status_var.set("Foto siap discan.")
        self.scan_button.configure(state="normal")
        try:
            self._show_image(self.input_image_label, self.photo_path, INPUT_PREVIEW_SIZE, "input_preview")
        except Exception as exc:
            self.photo_path = None
            self.scan_button.configure(state="disabled")
            self.status_var.set("Foto tidak bisa dibuka.")
            messagebox.showerror("DISC Checker", str(exc))
            return
        self._clear_result_preview()
        self.warning_label.configure(text="")
        self._render_empty_answers()

    def scan_photo(self) -> None:
        if not self.photo_path:
            messagebox.showwarning("DISC Checker", "Pilih foto terlebih dahulu.")
            return

        self.scan_button.configure(state="disabled")
        self.export_button.configure(state="disabled")
        self.status_var.set("Scanning foto...")
        photo_path = self.photo_path
        debug_dir = OUTPUT_DIR / dt.datetime.now().strftime("%Y%m%d_%H%M%S")

        def worker() -> None:
            try:
                result = scan_disc_image(photo_path, debug_dir=debug_dir)
            except Exception as exc:
                self.root.after(0, lambda error=exc: self._scan_failed(error))
                return
            self.root.after(0, lambda: self._scan_finished(result))

        threading.Thread(target=worker, daemon=True).start()

    def _scan_failed(self, error: Exception) -> None:
        self.scan_button.configure(state="normal")
        self.status_var.set("Scan gagal.")
        messagebox.showerror("DISC Checker", str(error))

    def _scan_finished(self, result: ScanResult) -> None:
        self.scan_result = result
        self.scan_button.configure(state="normal")
        self.export_button.configure(state="normal")
        self.status_var.set("Scan selesai. Cek jawaban sebelum export.")
        self.warning_label.configure(text=f"{len(result.warnings)} item perlu dicek manual." if result.warnings else "")
        self._render_answers(result)
        if result.debug_image:
            self._load_result_image(Path(result.debug_image))

    def _render_empty_answers(self) -> None:
        self._render_answer_rows([])

    def _render_answers(self, result: ScanResult) -> None:
        self._render_answer_rows(question_rows(result.questions))

    def _render_answer_rows(self, rows: list[dict[str, Any]]) -> None:
        for child in self.answer_frame.winfo_children():
            child.destroy()
        self.answer_vars = {}

        if not rows:
            ttk.Label(self.answer_frame, text="Belum ada hasil scan.").grid(row=0, column=0, sticky="w")
            return

        values = ("", "1", "2", "3", "4")
        for block in range(3):
            column = block * 5
            for offset, title in enumerate(("No", "P", "K", "Status")):
                ttk.Label(self.answer_frame, text=title).grid(
                    row=0,
                    column=column + offset,
                    padx=(0, 6),
                    pady=(0, 6),
                    sticky="w",
                )

        for row_data in rows:
            question = int(row_data["question"])
            row, column = answer_grid_position(question)
            p_var = tk.StringVar(value=str(row_data["p_option"] or ""))
            k_var = tk.StringVar(value=str(row_data["k_option"] or ""))
            self.answer_vars[question] = {"P": p_var, "K": k_var}

            ttk.Label(self.answer_frame, text=f"{question:02d}", width=3).grid(
                row=row,
                column=column,
                padx=(0, 4),
                pady=3,
                sticky="w",
            )
            ttk.Combobox(self.answer_frame, textvariable=p_var, values=values, width=3, state="readonly").grid(
                row=row, column=column + 1, padx=1, pady=3
            )
            ttk.Combobox(self.answer_frame, textvariable=k_var, values=values, width=3, state="readonly").grid(
                row=row, column=column + 2, padx=1, pady=3
            )
            ttk.Label(self.answer_frame, text=row_data["status"].upper(), width=6).grid(
                row=row, column=column + 3, padx=(6, 12), pady=3, sticky="w"
            )

    def export_excel(self) -> None:
        if not self.scan_result:
            messagebox.showwarning("DISC Checker", "Scan foto dulu sebelum export.")
            return
        if not TEMPLATE_PATH.exists():
            messagebox.showerror("DISC Checker", "DISC.xlsx tidak ditemukan di root project.")
            return

        folder = filedialog.askdirectory(title="Pilih folder output", initialdir=str(PROJECT_ROOT))
        if not folder:
            return

        try:
            path = export_disc_workbook(
                template_path=TEMPLATE_PATH,
                output_dir=Path(folder),
                participant=participant_payload(
                    self.name_var.get(),
                    self.age_var.get(),
                    self.gender_var.get(),
                    self.date_var.get(),
                ),
                answers=answer_payload_from_values(self.answer_vars),
            )
        except Exception as exc:
            messagebox.showerror("DISC Checker", str(exc))
            return

        self.status_var.set(f"Export selesai: {path.name}")
        messagebox.showinfo("DISC Checker", f"Excel tersimpan:\n{path}")

    def _clear_result_preview(self) -> None:
        self.result_image_base = None
        self.result_preview = None
        self.result_canvas.delete("all")
        self.result_canvas.create_text(16, 16, anchor="nw", text="Overlay hasil scan akan tampil di sini", fill="#65717f")
        self.result_canvas.configure(scrollregion=(0, 0, 1, 1))
        self.zoom_var.set(100)

    def _load_result_image(self, path: Path) -> None:
        self.result_image_base = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
        self.fit_result_image()

    def fit_result_image(self) -> None:
        if self.result_image_base is None:
            return
        box = (
            max(1, self.result_canvas.winfo_width() - 20),
            max(1, self.result_canvas.winfo_height() - 20),
        )
        self.zoom_var.set(fit_zoom_percent(self.result_image_base.size, box))
        self._render_result_image()

    def zoom_result(self, delta: int) -> None:
        if self.result_image_base is None:
            return
        self.zoom_var.set(clamp_zoom(self.zoom_var.get() + delta))
        self._render_result_image()

    def _render_result_image(self) -> None:
        if self.result_image_base is None:
            self._clear_result_preview()
            return
        size = zoom_image_size(self.result_image_base.size, self.zoom_var.get())
        image = self.result_image_base.resize(size, Image.Resampling.LANCZOS)
        self.result_preview = ImageTk.PhotoImage(image)
        self.result_canvas.delete("all")
        self.result_canvas_image = self.result_canvas.create_image(0, 0, anchor="nw", image=self.result_preview)
        self.result_canvas.configure(scrollregion=(0, 0, size[0], size[1]))

    def _show_image(self, label: ttk.Label, path: Path, box_size: tuple[int, int], attr_name: str) -> None:
        image = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
        image = image.resize(fit_image_size(image.size, box_size), Image.Resampling.LANCZOS)
        preview = ImageTk.PhotoImage(image)
        setattr(self, attr_name, preview)
        label.configure(image=preview, text="")


def main() -> None:
    root = tk.Tk()
    ttk.Style(root).theme_use("clam")
    DiscCheckerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
