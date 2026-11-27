"""
Conway's Game of Life — NumPy + tkinter（带参数设置）
运行: python life_gui.py
依赖: pip install numpy
"""

import tkinter as tk
from tkinter import ttk
import numpy as np

# ---------------- 默认参数 ----------------
ROWS, COLS = 60, 90
CELL = 10
ALIVE_COLOR = "#39FF14"
DEAD_COLOR  = "#101010"

NEIGHBORS = [(-1, -1), (-1, 0), (-1, 1),
             ( 0, -1),          ( 0, 1),
             ( 1, -1), ( 1, 0), ( 1, 1)]


def life_step(board):
    """一次性计算下一代；边界环绕。"""
    n = np.zeros(board.shape, dtype=np.uint8)
    for di, dj in NEIGHBORS:
        n += np.roll(np.roll(board, di, axis=0), dj, axis=1)
    return ((n == 3) | ((board == 1) & (n == 2))).astype(np.uint8)


class LifeApp:
    def __init__(self, root):
        self.root = root
        root.title("Conway's Game of Life — NumPy + Tkinter")
        root.resizable(True, True)            # ← 窗口可以拖动大小

        self.rows, self.cols, self.cell = ROWS, COLS, CELL
        self.refresh_interval = 1             # 每 N 代渲染一次
        self.interval_ms      = 100           # 每批计算之间的毫秒

        self.board = np.zeros((self.rows, self.cols), dtype=np.uint8)
        self.prev  = self.board.copy()
        self.rects = [[None] * self.cols for _ in range(self.rows)]

        self.running = False
        self.after_id = None
        self.generation = 0
        self.last_paint_cell = None
        self._initialized = False

        self._build_ui()
        self._rebuild_grid()   # 第一次按默认参数建网格
        self.randomize()

    # ==================== UI ====================
    def _build_ui(self):
        # ---- 控制栏（最底） ----
        ctrl = ttk.Frame(self.root)
        ctrl.pack(side=tk.BOTTOM, fill=tk.X, padx=4, pady=4)

        self.btn_toggle = ttk.Button(ctrl, text="▶ 开始", width=8, command=self.toggle)
        self.btn_toggle.pack(side=tk.LEFT, padx=2)
        ttk.Button(ctrl, text="单步", width=6, command=self.step_once).pack(side=tk.LEFT, padx=2)
        ttk.Button(ctrl, text="清空", width=6, command=self.clear).pack(side=tk.LEFT, padx=2)
        ttk.Button(ctrl, text="随机", width=6, command=self.randomize).pack(side=tk.LEFT, padx=2)

        ttk.Label(ctrl, text="速度(ms)").pack(side=tk.LEFT, padx=(12, 2))
        self.speed = ttk.Scale(ctrl, from_=10, to=1000, orient=tk.HORIZONTAL,
                               length=150, command=self.set_speed)
        self.speed.set(self.interval_ms)
        self.speed.pack(side=tk.LEFT)

        self.status = ttk.Label(ctrl, text="第 0 代   存活 0")
        self.status.pack(side=tk.RIGHT, padx=8)

        # ---- 参数栏（控制栏上方） ----
        param = ttk.LabelFrame(self.root, text="参数设置")
        param.pack(side=tk.BOTTOM, fill=tk.X, padx=4, pady=2)

        ttk.Label(param, text="行数").pack(side=tk.LEFT, padx=(6, 2))
        self.var_rows = tk.IntVar(value=self.rows)
        ttk.Spinbox(param, from_=5, to=200, textvariable=self.var_rows,
                    width=5).pack(side=tk.LEFT, padx=2)

        ttk.Label(param, text="列数").pack(side=tk.LEFT, padx=(8, 2))
        self.var_cols = tk.IntVar(value=self.cols)
        ttk.Spinbox(param, from_=5, to=200, textvariable=self.var_cols,
                    width=5).pack(side=tk.LEFT, padx=2)

        ttk.Label(param, text="格子像素").pack(side=tk.LEFT, padx=(8, 2))
        self.var_cell = tk.IntVar(value=self.cell)
        ttk.Spinbox(param, from_=2, to=40, textvariable=self.var_cell,
                    width=4).pack(side=tk.LEFT, padx=2)

        ttk.Label(param, text="刷新间隔(代)").pack(side=tk.LEFT, padx=(12, 2))
        self.var_refresh = tk.IntVar(value=self.refresh_interval)
        ttk.Spinbox(param, from_=1, to=100000, textvariable=self.var_refresh,
                    width=7).pack(side=tk.LEFT, padx=2)

        ttk.Button(param, text="应用", command=self._rebuild_grid).pack(side=tk.LEFT, padx=8)

        # ---- Canvas + 滚动条（填满剩余区域） ----
        canvas_frame = ttk.Frame(self.root)
        canvas_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        self.canvas = tk.Canvas(canvas_frame, bg=DEAD_COLOR, highlightthickness=0)
        self.canvas.grid(row=0, column=0, sticky="nsew")

        vbar = ttk.Scrollbar(canvas_frame, orient=tk.VERTICAL, command=self.canvas.yview)
        vbar.grid(row=0, column=1, sticky="ns")
        hbar = ttk.Scrollbar(canvas_frame, orient=tk.HORIZONTAL, command=self.canvas.xview)
        hbar.grid(row=1, column=0, sticky="ew")
        self.canvas.configure(yscrollcommand=vbar.set, xscrollcommand=hbar.set)

        canvas_frame.rowconfigure(0, weight=1)
        canvas_frame.columnconfigure(0, weight=1)

        self.canvas.bind("<Button-1>", self.on_paint)
        self.canvas.bind("<B1-Motion>", self.on_paint)
        self.canvas.bind("<ButtonRelease-1>",
                         lambda e: setattr(self, "last_paint_cell", None))

    # ==================== 网格重建 ====================
    def _rebuild_grid(self):
        """读取参数 → 销毁旧网格 → 重建 canvas 与 board"""
        if self.running:
            self.toggle()

        try:
            r    = int(self.var_rows.get())
            c    = int(self.var_cols.get())
            cell = int(self.var_cell.get())
            ref  = int(self.var_refresh.get())
        except (tk.TclError, ValueError):
            return

        r    = max(5, min(r, 200))
        c    = max(5, min(c, 200))
        cell = max(2, min(cell, 40))
        ref  = max(1, ref)

        self.var_rows.set(r); self.var_cols.set(c)
        self.var_cell.set(cell); self.var_refresh.set(ref)

        self.rows, self.cols, self.cell = r, c, cell
        self.refresh_interval = ref

        self.canvas.delete("all")
        W, H = self.cols * self.cell, self.rows * self.cell
        self.canvas.configure(scrollregion=(0, 0, W, H))

        self.rects = [[None] * self.cols for _ in range(self.rows)]
        for i in range(self.rows):
            y = i * self.cell
            for j in range(self.cols):
                x = j * self.cell
                self.rects[i][j] = self.canvas.create_rectangle(
                    x, y, x + self.cell - 1, y + self.cell - 1,
                    fill=DEAD_COLOR, outline="", width=0)

        self.board = np.zeros((self.rows, self.cols), dtype=np.uint8)
        self.prev  = self.board.copy()
        self.generation = 0
        self.update_status()

        # 只在第一次自动设定窗口初始尺寸；之后由用户拖动
        if not self._initialized:
            w = min(W + 40, 1400)
            h = min(H + 200, 900)
            self.root.geometry(f"{w}x{h}")
            self._initialized = True

    # ==================== 绘图 ====================
    def update_view(self):
        changed = np.argwhere(self.board != self.prev)
        for r, c in changed:
            color = ALIVE_COLOR if self.board[r, c] else DEAD_COLOR
            self.canvas.itemconfig(self.rects[r][c], fill=color)
        self.prev = self.board.copy()
        self.update_status()

    def update_status(self):
        self.status.config(
            text=f"第 {self.generation} 代   "
                 f"存活 {int(self.board.sum())}   刷新/{self.refresh_interval}代")

    # ==================== 主循环 ====================
    def tick(self):
        if not self.running:
            return
        b = self.board
        for _ in range(self.refresh_interval):   # 每批算 N 代
            b = life_step(b)
        self.board = b
        self.generation += self.refresh_interval
        self.update_view()
        self.after_id = self.root.after(self.interval_ms, self.tick)

    def toggle(self):
        self.running = not self.running
        if self.running:
            self.btn_toggle.config(text="⏸ 暂停")
            self.after_id = self.root.after(1, self.tick)  # 让 UI 先刷新
        else:
            self.btn_toggle.config(text="▶ 开始")
            if self.after_id is not None:
                self.root.after_cancel(self.after_id)
                self.after_id = None

    def step_once(self):
        if self.running:
            self.toggle()
        self.board = life_step(self.board)
        self.generation += 1
        self.update_view()

    def clear(self):
        self.board[:] = 0
        self.generation = 0
        self.update_view()

    def randomize(self):
        if self.board is None:
            return
        self.board = (np.random.random((self.rows, self.cols)) < 0.25).astype(np.uint8)
        self.generation = 0
        self.update_view()

    # ==================== 交互 ====================
    def set_speed(self, value):
        self.interval_ms = int(float(value))
        if self.running and self.after_id is not None:
            self.root.after_cancel(self.after_id)
            self.after_id = self.root.after(self.interval_ms, self.tick)

    def on_paint(self, event):
        cx = self.canvas.canvasx(event.x)
        cy = self.canvas.canvasy(event.y)
        col = int(cx) // self.cell
        row = int(cy) // self.cell
        if not (0 <= row < self.rows and 0 <= col < self.cols):
            return
        if (row, col) == self.last_paint_cell:
            return
        self.last_paint_cell = (row, col)
        self.board[row, col] ^= 1
        self.update_view()


if __name__ == "__main__":
    root = tk.Tk()
    LifeApp(root)
    root.mainloop()
