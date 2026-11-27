"""
Conway's Game of Life — NumPy + tkinter
运行: python life_gui.py   (需要: pip install numpy)
"""

import tkinter as tk
import numpy as np

# ---------------- 基本参数 ----------------
ROWS, COLS = 60, 90          # 棋盘行列
CELL = 10                    # 每格像素
W, H = COLS * CELL, ROWS * CELL

ALIVE_COLOR = "#39FF14"
DEAD_COLOR  = "#101010"

# 8 邻居偏移
NEIGHBORS = [(-1, -1), (-1, 0), (-1, 1),
             ( 0, -1),          ( 0, 1),
             ( 1, -1), ( 1, 0), ( 1, 1)]


def life_step(board):
    """一次性计算下一代；边界环绕。返回新的 uint8 矩阵。"""
    n = np.zeros(board.shape, dtype=np.uint8)
    for di, dj in NEIGHBORS:
        n += np.roll(np.roll(board, di, axis=0), dj, axis=1)

    # 三规则合并:
    #   活细胞 n in (2,3) 继续活；死细胞 n == 3 新生
    return ((n == 3) | ((board == 1) & (n == 2))).astype(np.uint8)


class LifeApp:
    def __init__(self, root):
        self.root = root
        root.title("Conway's Game of Life — NumPy + Tkinter")
        root.resizable(False, False)

        self.board = np.zeros((ROWS, COLS), dtype=np.uint8)
        self.prev  = self.board.copy()
        self.running = False
        self.interval = 100          # 毫秒
        self.after_id = None
        self.generation = 0
        self.last_paint_cell = None

        # ---------- 画布 ----------
        self.canvas = tk.Canvas(root, width=W, height=H,
                                bg=DEAD_COLOR, highlightthickness=0)
        self.canvas.pack(side=tk.TOP)

        # 预创建所有矩形（之后只改颜色，不重建）
        self.rects = [[None] * COLS for _ in range(ROWS)]
        for r in range(ROWS):
            y = r * CELL
            for c in range(COLS):
                x = c * CELL
                self.rects[r][c] = self.canvas.create_rectangle(
                    x, y, x + CELL - 1, y + CELL - 1,
                    fill=DEAD_COLOR, outline="", width=0)

        # ---------- 控制栏 ----------
        bar = tk.Frame(root)
        bar.pack(side=tk.BOTTOM, fill=tk.X)

        self.btn_toggle = tk.Button(bar, text="▶ 开始", width=8, command=self.toggle)
        self.btn_toggle.pack(side=tk.LEFT, padx=4, pady=4)

        tk.Button(bar, text="单步", width=6, command=self.step_once).pack(side=tk.LEFT, padx=4)
        tk.Button(bar, text="清空", width=6, command=self.clear).pack(side=tk.LEFT, padx=4)
        tk.Button(bar, text="随机", width=6, command=self.randomize).pack(side=tk.LEFT, padx=4)

        tk.Label(bar, text="速度").pack(side=tk.LEFT, padx=(12, 2))
        self.speed = tk.Scale(bar, from_=10, to=500, orient=tk.HORIZONTAL,
                              showvalue=False, length=150,
                              command=self.set_speed)
        self.speed.set(self.interval)
        self.speed.pack(side=tk.LEFT)

        self.status = tk.Label(bar, text="第 0 代   存活 0")
        self.status.pack(side=tk.RIGHT, padx=8)

        # ---------- 鼠标交互 ----------
        self.canvas.bind("<Button-1>", self.on_paint)
        self.canvas.bind("<B1-Motion>", self.on_paint)

        # 初始图案
        self.randomize()

    # ================= 逻辑 =================
    def update_view(self):
        """只刷新状态发生变化的格子"""
        changed = np.argwhere(self.board != self.prev)
        for r, c in changed:
            color = ALIVE_COLOR if self.board[r, c] else DEAD_COLOR
            self.canvas.itemconfig(self.rects[r][c], fill=color)
        self.prev = self.board.copy()
        self.status.config(text=f"第 {self.generation} 代   存活 {int(self.board.sum())}")

    def tick(self):
        if not self.running:
            return
        self.board = life_step(self.board)
        self.generation += 1
        self.update_view()
        self.after_id = self.root.after(self.interval, self.tick)

    def toggle(self):
        self.running = not self.running
        if self.running:
            self.btn_toggle.config(text="⏸ 暂停")
            self.tick()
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
        self.board = (np.random.random((ROWS, COLS)) < 0.25).astype(np.uint8)
        self.generation = 0
        self.update_view()

    def set_speed(self, value):
        self.interval = int(float(value))
        # 运行中改速度：取消当前定时器，用新间隔重启
        if self.running and self.after_id is not None:
            self.root.after_cancel(self.after_id)
            self.after_id = self.root.after(self.interval, self.tick)

    # ================= 鼠标 =================
    def on_paint(self, event):
        r, c = event.y // CELL, event.x // CELL
        if not (0 <= r < ROWS and 0 <= c < COLS):
            return
        if (r, c) == self.last_paint_cell:   # 拖拽时避免同一格反复切换
            return
        self.last_paint_cell = (r, c)
        self.board[r, c] ^= 1
        self.update_view()


if __name__ == "__main__":
    root = tk.Tk()
    LifeApp(root)
    root.mainloop()
