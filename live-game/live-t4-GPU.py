"""生命游戏。依赖：numpy、pillow、tkinter；NVIDIA 加速可选装 CUDA 版 PyTorch。"""
from collections import Counter
import tkinter as tk
from tkinter import messagebox, ttk

import numpy as np
from PIL import Image, ImageTk


FIXED, WRAP, OPEN = "固定边界", "环绕边界", "无边界"
AUTO, CPU, GPU = "自动", "CPU", "NVIDIA GPU"
OFFSETS = [(y, x) for y in (-1, 0, 1) for x in (-1, 0, 1) if y or x]
RNG = np.random.default_rng()


class Board:
    def __init__(self, rows, cols, boundary, device):
        self.rows, self.cols, self.boundary = rows, cols, boundary
        self.tensor = None
        self.array = None
        self.cells = set()
        self.backend = "CPU（稀疏）"
        if boundary == OPEN:
            return
        area = rows * cols
        if device != CPU:
            try:
                import torch
                if not torch.cuda.is_available():
                    raise RuntimeError("CUDA 不可用")
                # 为邻居计数、边界填充和下一代留出显存。
                free, _ = torch.cuda.mem_get_info()
                if (rows + 2) * (cols + 2) * 8 > free:
                    raise RuntimeError("可用显存不足")
                self.tensor = torch.zeros((rows, cols), dtype=torch.uint8, device="cuda")
                self.backend = f"NVIDIA GPU（{torch.cuda.get_device_name()}）"
                return
            except (ImportError, OSError, RuntimeError, OverflowError) as exc:
                if device == GPU:
                    raise ValueError(f"无法使用 NVIDIA GPU：{exc}") from exc
        # 巨大的有限棋盘也可以为空，不按其外接矩形强制分配内存。
        if area <= 16_000_000:
            self.array = np.zeros((rows, cols), dtype=np.uint8)
            self.backend = "CPU（NumPy）"

    def contains(self, y, x):
        return self.boundary == OPEN or (0 <= y < self.rows and 0 <= x < self.cols)

    def dense(self):
        return self.array if self.tensor is None else self.tensor

    def step(self):
        grid = self.dense()
        if grid is None:
            counts = Counter()
            for y, x in self.cells:
                for dy, dx in OFFSETS:
                    ny, nx = y + dy, x + dx
                    if self.boundary == WRAP:
                        ny %= self.rows
                        nx %= self.cols
                    if self.contains(ny, nx):
                        counts[ny, nx] += 1
            self.cells = {p for p, n in counts.items() if n == 3 or (n == 2 and p in self.cells)}
            return

        if self.tensor is None:
            padded = np.pad(grid, 1, mode="wrap" if self.boundary == WRAP else "constant")
            counts = np.zeros_like(grid)
        else:
            from torch.nn.functional import pad
            mode = "circular" if self.boundary == WRAP else "constant"
            padded = pad(grid[None, None], (1, 1, 1, 1), mode=mode)[0, 0]
            counts = grid.new_zeros(grid.shape)
        for dy, dx in OFFSETS:
            y, x = dy + 1, dx + 1
            counts += padded[y:y + self.rows, x:x + self.cols]
        grid[:] = (counts == 3) | ((counts == 2) & (grid == 1))

    def clear(self):
        if self.dense() is None:
            self.cells.clear()
        else:
            self.dense()[:] = 0

    def randomize(self):
        grid = self.dense()
        if self.tensor is not None:
            grid.random_(0, 4)
            grid[:] = grid == 0
        elif self.array is not None:
            grid[:] = RNG.integers(4, size=grid.shape, dtype=np.uint8) == 0
        else:
            # 分块生成；无边界模式只在指定矩形内播种。
            cells = set()
            area = self.rows * self.cols
            for start in range(0, area, 65536):
                block = RNG.integers(4, size=min(65536, area - start), dtype=np.uint8)
                cells.update(divmod(start + int(i), self.cols) for i in np.flatnonzero(block == 0))
            self.cells = cells

    def toggle(self, y, x):
        if self.dense() is None:
            self.cells.symmetric_difference_update([(y, x)])
        else:
            self.dense()[y, x] ^= 1

    def visible(self, y, x, h, w):
        grid = self.dense()
        if grid is not None:
            part = grid[y:y + h, x:x + w]
            return part.cpu().numpy() if self.tensor is not None else part
        part = np.zeros((h, w), dtype=np.uint8)
        if len(self.cells) < h * w:
            for cy, cx in self.cells:
                if y <= cy < y + h and x <= cx < x + w:
                    part[cy - y, cx - x] = 1
        else:
            for i, j in np.ndindex(h, w):
                part[i, j] = (y + i, x + j) in self.cells
        return part

    def population(self):
        if self.tensor is not None:
            return self.tensor.count_nonzero().item()
        return np.count_nonzero(self.array) if self.array is not None else len(self.cells)


class LifeApp:
    def __init__(self, root):
        self.root = root
        root.title("生命游戏 — CPU / NVIDIA GPU")
        root.geometry("1100x900")
        self.size, self.refresh, self.delay = 4, 1, 100
        self.left = self.top = self.generation = 0
        self.running = False
        self.timer = self.last_cell = None
        self.device = AUTO
        self.board = Board(200, 200, WRAP, AUTO)
        self.board.randomize()

        params = ttk.Frame(root)
        params.pack(fill="x")
        self.rows = self.entry(params, "行数", 200)
        self.cols = self.entry(params, "列数", 200)
        self.pixels = self.entry(params, "单元边长(px)", self.size)
        self.frames = self.entry(params, "刷新间隔(代)", self.refresh)
        self.boundary = self.choice(params, "边界", (WRAP, FIXED, OPEN))
        self.compute = self.choice(params, "计算设备", (AUTO, CPU, GPU))
        ttk.Button(params, text="应用", command=self.apply).pack(side="left")

        ctrl = ttk.Frame(root)
        ctrl.pack(fill="x")
        self.run_btn = ttk.Button(ctrl, text="开始", command=self.play)
        self.run_btn.pack(side="left")
        for label, action in [("单步", self.single), ("清空", self.clear), ("随机", self.randomize)]:
            ttk.Button(ctrl, text=label, command=action).pack(side="left")
        self.speed = self.entry(ctrl, "速度间隔(0–2000 ms)", self.delay)
        self.speed.bind("<Return>", self.set_speed)
        self.speed.bind("<FocusOut>", self.set_speed)
        ttk.Label(ctrl, text="左键绘制 · 右键拖动平移").pack(side="left", padx=8)
        self.status = ttk.Label(root)
        self.status.pack(side="bottom", fill="x")
        self.canvas = tk.Canvas(root, bg="#404040", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.image = self.canvas.create_image(0, 0, anchor="nw")
        self.canvas.bind("<Configure>", self.draw)
        self.canvas.bind("<Button-1>", self.paint)
        self.canvas.bind("<B1-Motion>", self.paint)
        self.canvas.bind("<ButtonRelease-1>", lambda _: setattr(self, "last_cell", None))
        self.canvas.bind("<Button-3>", self.start_pan)
        self.canvas.bind("<B3-Motion>", self.pan)

    @staticmethod
    def entry(frame, label, value):
        ttk.Label(frame, text=label).pack(side="left", padx=(5, 1))
        field = ttk.Entry(frame, width=7)
        field.insert(0, str(value))
        field.pack(side="left")
        return field

    @staticmethod
    def choice(frame, label, values):
        ttk.Label(frame, text=label).pack(side="left", padx=(5, 1))
        field = ttk.Combobox(frame, width=10, state="readonly", values=values)
        field.current(0)
        field.pack(side="left")
        return field

    def apply(self):
        try:
            rows, cols, size, refresh = (int(f.get()) for f in
                                         (self.rows, self.cols, self.pixels, self.frames))
            if min(rows, cols, size, refresh) < 1:
                raise ValueError
        except ValueError:
            messagebox.showerror("参数错误", "行数、列数、单元边长和刷新间隔必须是正整数。")
            return
        mode, device = self.boundary.get(), self.compute.get()
        old = self.board
        rebuild = (mode, device) != (old.boundary, self.device)
        if mode != OPEN and (rows, cols) != (old.rows, old.cols):
            rebuild = True
        if rebuild:
            if old.population() and not messagebox.askyesno("重建棋盘", "更改棋盘或计算设备将清空当前棋局，继续吗？"):
                return
            try:
                board = Board(rows, cols, mode, device)
            except (ValueError, MemoryError) as exc:
                messagebox.showerror("无法建立棋盘", str(exc))
                return
            self.stop()
            self.board, self.device = board, device
            self.generation = self.left = self.top = 0
        else:
            old.rows, old.cols = rows, cols
        self.size, self.refresh = size, refresh
        self.draw()

    def draw(self, event=None):
        cw, ch = self.canvas.winfo_width(), self.canvas.winfo_height()
        # 视野原点按格计；先裁剪，再着色，避免创建棋盘大小的贴图。
        s = self.size
        x, y = self.left, self.top
        right, bottom = x + (cw + s - 1) // s, y + (ch + s - 1) // s
        if self.board.boundary != OPEN:
            x, y = max(0, x), max(0, y)
            right, bottom = min(right, self.board.cols), min(bottom, self.board.rows)
        if right > x and bottom > y:
            ox, oy = (x - self.left) * s, (y - self.top) * s
            cells = self.board.visible(y, x, bottom - y, right - x)
            w, h = min(cw - ox, cells.shape[1] * s), min(ch - oy, cells.shape[0] * s)
            xs = np.arange(w) // min(w, s)
            ys = np.arange(h) // min(h, s)
            palette = np.array([[16, 16, 16], [57, 255, 20]], dtype=np.uint8)
            self.photo = ImageTk.PhotoImage(Image.fromarray(palette[cells[np.ix_(ys, xs)]]))
            self.canvas.coords(self.image, ox, oy)
            self.canvas.itemconfigure(self.image, image=self.photo)
        else:
            self.canvas.itemconfigure(self.image, image="")
        self.status.config(text=f"{self.board.boundary} · {self.board.backend}   第 {self.generation} 代   "
                                f"存活 {self.board.population()}   视野左上（行, 列）：{self.top}, {self.left}")

    def paint(self, event):
        cell = self.top + event.y // self.size, self.left + event.x // self.size
        if cell != self.last_cell and self.board.contains(*cell):
            self.board.toggle(*cell)
            self.last_cell = cell
            self.draw()

    def start_pan(self, event):
        self.drag = event.x, event.y, self.left, self.top

    def pan(self, event):
        x, y, left, top = self.drag
        self.left = left + (x - event.x) // self.size
        self.top = top + (y - event.y) // self.size
        self.draw()

    def set_speed(self, event=None):
        try:
            delay = max(0, min(2000, int(self.speed.get())))
        except ValueError:
            delay = self.delay
        self.speed.delete(0, "end")
        self.speed.insert(0, str(delay))
        if delay != self.delay and self.running:
            self.root.after_cancel(self.timer)
            self.timer = self.root.after(delay, self.tick)
        self.delay = delay

    def stop(self):
        self.running = False
        self.run_btn.config(text="开始")
        if self.timer is not None:
            self.root.after_cancel(self.timer)
            self.timer = None

    def play(self):
        if self.running:
            self.stop()
        else:
            self.set_speed()
            self.running = True
            self.run_btn.config(text="暂停")
            self.timer = self.root.after(0, self.tick)

    def tick(self):
        self.timer = None
        if self.advance(self.refresh):
            # 先让 Tk 完成重绘，0 ms 模式也能正常显示和暂停。
            self.timer = self.root.after_idle(self.queue_tick)

    def queue_tick(self):
        self.timer = self.root.after(self.delay, self.tick)

    def advance(self, steps):
        try:
            for _ in range(steps):
                self.board.step()
                self.generation += 1
            self.draw()
            return True
        except (MemoryError, RuntimeError) as exc:
            self.stop()
            messagebox.showerror("演化失败", str(exc) or "内存不足")
            return False

    def single(self):
        self.stop()
        self.advance(1)

    def clear(self):
        self.board.clear()
        self.generation = 0
        self.draw()

    def randomize(self):
        area = self.board.rows * self.board.cols
        if self.board.dense() is None and area > 4_000_000:
            if not messagebox.askyesno("随机填充", f"预计生成约 {area // 4} 个活细胞，可能占用大量内存。继续吗？"):
                return
        try:
            self.board.randomize()
        except (MemoryError, RuntimeError) as exc:
            messagebox.showerror("随机填充失败", str(exc) or "内存不足")
            return
        self.generation = 0
        self.draw()


if __name__ == "__main__":
    root = tk.Tk()
    LifeApp(root)
    root.mainloop()
