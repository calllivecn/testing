"""
Conway's Game of Life — NumPy + tkinter + PIL 贴图版
依赖: pip install numpy pillow
"""
import tkinter as tk
from tkinter import ttk
import numpy as np
from PIL import Image, ImageTk

ALIVE = np.array([57, 255, 20], dtype=np.uint8)
DEAD  = np.array([16, 16, 16], dtype=np.uint8)
NEIGHBORS = [(-1,-1),(-1,0),(-1,1),(0,-1),(0,1),(1,-1),(1,0),(1,1)]

def life_step(board):
    n = np.zeros(board.shape, dtype=np.uint8)
    for di, dj in NEIGHBORS:
        n += np.roll(np.roll(board, di, 0), dj, 1)
    return ((n == 3) | ((board == 1) & (n == 2))).astype(np.uint8)

class LifeApp:
    def __init__(self, root):
        self.root = root
        root.title("Conway's Game of Life — NumPy + PIL")
        root.resizable(True, True)

        self.rows, self.cols = 200, 200
        self.cell_px = 4
        self.refresh_interval = 1
        self.interval_ms = 100
        self.board = np.zeros((self.rows, self.cols), dtype=np.uint8)
        self.running = False
        self.after_id = None
        self.generation = 0
        self.photo = None
        self._init = False

        self._build_ui()
        self._rebuild_grid()
        self.randomize()

    def _build_ui(self):
        ctrl = ttk.Frame(self.root); ctrl.pack(side=tk.BOTTOM, fill=tk.X, padx=4, pady=4)
        self.btn = ttk.Button(ctrl, text="▶ 开始", width=8, command=self.toggle); self.btn.pack(side=tk.LEFT, padx=2)
        ttk.Button(ctrl, text="单步", width=6, command=self.step_once).pack(side=tk.LEFT, padx=2)
        ttk.Button(ctrl, text="清空", width=6, command=self.clear).pack(side=tk.LEFT, padx=2)
        ttk.Button(ctrl, text="随机", width=6, command=self.randomize).pack(side=tk.LEFT, padx=2)
        ttk.Label(ctrl, text="速度间隔(0–2000 ms)").pack(side=tk.LEFT, padx=(12,2))
        self.var_speed = tk.StringVar(value=str(self.interval_ms))
        speed = ttk.Entry(ctrl, textvariable=self.var_speed, width=6)
        speed.pack(side=tk.LEFT)
        speed.bind("<Return>", self.set_speed)
        speed.bind("<FocusOut>", self.set_speed)
        self.status = ttk.Label(ctrl, text=""); self.status.pack(side=tk.RIGHT, padx=8)

        param = ttk.LabelFrame(self.root, text="参数设置")
        param.pack(side=tk.BOTTOM, fill=tk.X, padx=4, pady=2)
        ttk.Label(param, text="行数").pack(side=tk.LEFT, padx=(6,2))
        self.var_rows = tk.IntVar(value=self.rows)
        ttk.Spinbox(param, from_=5, to=20000, textvariable=self.var_rows, width=7).pack(side=tk.LEFT, padx=2)
        ttk.Label(param, text="列数").pack(side=tk.LEFT, padx=(8,2))
        self.var_cols = tk.IntVar(value=self.cols)
        ttk.Spinbox(param, from_=5, to=20000, textvariable=self.var_cols, width=7).pack(side=tk.LEFT, padx=2)
        ttk.Label(param, text="刷新间隔(代)").pack(side=tk.LEFT, padx=(12,2))
        self.var_refresh = tk.IntVar(value=self.refresh_interval)
        ttk.Spinbox(param, from_=1, to=100000, textvariable=self.var_refresh, width=8).pack(side=tk.LEFT, padx=2)
        ttk.Label(param, text="单元边长(px)").pack(side=tk.LEFT, padx=(12,2))
        self.var_cell = tk.StringVar(value=str(self.cell_px))
        ttk.Entry(param, textvariable=self.var_cell, width=5).pack(side=tk.LEFT)
        ttk.Button(param, text="应用", command=self._rebuild_grid).pack(side=tk.LEFT, padx=8)

        self.canvas = tk.Canvas(self.root, bg="#101010", highlightthickness=0)
        self.canvas.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self.img_item = self.canvas.create_image(0, 0, anchor="nw")

        self.canvas.bind("<Button-1>", self.on_paint)
        self.canvas.bind("<Configure>", lambda e: self.update_view())
        self.canvas.bind("<B1-Motion>", self.on_paint)
        self.canvas.bind("<ButtonRelease-1>", lambda e: setattr(self, "_last_paint", None))

    def _rebuild_grid(self):
        try:
            r = int(self.var_rows.get()); c = int(self.var_cols.get())
            ref = int(self.var_refresh.get())
            size = max(1, int(self.var_cell.get()))
        except (tk.TclError, ValueError):
            self.var_cell.set(str(self.cell_px))
            return
        self.cell_px = size
        self.var_cell.set(str(size))
        r = max(5, min(r, 20000)); c = max(5, min(c, 20000)); ref = max(1, ref)
        self.var_rows.set(r); self.var_cols.set(c); self.var_refresh.set(ref)
        self.refresh_interval = ref
        if (r, c) != (self.rows, self.cols):
            if self.running: self.toggle()
            self.rows, self.cols = r, c
            self.board = np.zeros((r, c), dtype=np.uint8)
            self.generation = 0
        if not self._init:
            self.root.geometry("1100x900"); self._init = True
        self.update_view()

    def update_view(self):
        cw = max(self.canvas.winfo_width(), 1)
        ch = max(self.canvas.winfo_height(), 1)
        # 只渲染可见区域，窗口边缘允许显示半个格子。
        width = min(cw, self.cols * self.cell_px)
        height = min(ch, self.rows * self.cell_px)
        xs = np.arange(width) // min(width, self.cell_px)
        ys = np.arange(height) // min(height, self.cell_px)
        visible = self.board[np.ix_(ys, xs)]
        rgb = np.empty((height, width, 3), dtype=np.uint8)
        rgb[:] = DEAD
        rgb[visible == 1] = ALIVE
        img = Image.fromarray(rgb, "RGB")
        self.photo = ImageTk.PhotoImage(img)
        self.canvas.itemconfig(self.img_item, image=self.photo)
        self.status.config(text=f"第 {self.generation} 代  存活 {int(self.board.sum())}  "
                                f"刷新/{self.refresh_interval}代  {self.rows}x{self.cols}")

    def tick(self):
        if not self.running: return
        b = self.board
        for _ in range(self.refresh_interval):
            b = life_step(b)
        self.board = b
        self.generation += self.refresh_interval
        self.update_view()
        self.schedule_tick()

    def schedule_tick(self):
        if self.interval_ms == 0:
            self.after_id = self.root.after_idle(self.queue_immediate_tick)
        else:
            self.after_id = self.root.after(self.interval_ms, self.tick)

    def queue_immediate_tick(self):
        self.after_id = self.root.after(0, self.tick)

    def toggle(self):
        if not self.running:
            self.set_speed()
        self.running = not self.running
        if self.running:
            self.btn.config(text="⏸ 暂停")
            self.after_id = self.root.after(1, self.tick)
        else:
            self.btn.config(text="▶ 开始")
            if self.after_id: self.root.after_cancel(self.after_id); self.after_id = None

    def step_once(self):
        if self.running: self.toggle()
        self.board = life_step(self.board); self.generation += 1; self.update_view()

    def clear(self):
        self.board[:] = 0; self.generation = 0; self.update_view()

    def randomize(self):
        self.board = (np.random.random((self.rows, self.cols)) < 0.25).astype(np.uint8)
        self.generation = 0; self.update_view()

    def set_speed(self, event=None):
        try:
            interval = max(0, min(2000, int(self.var_speed.get())))
        except ValueError:
            interval = self.interval_ms
        self.var_speed.set(str(interval))
        if interval == self.interval_ms: return
        self.interval_ms = interval
        if self.running and self.after_id:
            self.root.after_cancel(self.after_id)
            self.schedule_tick()

    def on_paint(self, e):
        col = e.x // self.cell_px
        row = e.y // self.cell_px
        if not (0 <= row < self.rows and 0 <= col < self.cols): return
        if getattr(self, "_last_paint", None) == (row, col): return
        self._last_paint = (row, col)
        self.board[row, col] ^= 1
        self.update_view()

if __name__ == "__main__":
    root = tk.Tk(); LifeApp(root); root.mainloop()
