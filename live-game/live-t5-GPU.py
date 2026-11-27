"""生命游戏。基础依赖：numpy、pillow、tkinter；计算加速：CUDA 版 PyTorch。
GPU 直绘还需要 PyOpenGL、pyopengltk、与 PyTorch CUDA 主版本匹配的 cuda-bindings
（例如 CUDA 12：pip install PyOpenGL pyopengltk 'cuda-bindings>=12.9,<13'）。
需要同一 NVIDIA GPU 提供 CUDA 与桌面 OpenGL 3.3 上下文；否则使用 Pillow。
"""
from collections import Counter
from itertools import islice
from time import perf_counter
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
        self._population = 0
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

    def copy_from(self, source):
        """装入同尺寸棋局；新棋盘完全就绪后才由界面接管。"""
        if self.dense() is None and source.dense() is None:
            self.cells = source.cells.copy()
        elif source.dense() is None:
            points = iter(source.cells)
            while batch := list(islice(points, 65536)):
                ys, xs = zip(*batch)
                self.dense()[list(ys), list(xs)] = 1
        elif self.tensor is not None and source.tensor is not None:
            self.tensor.copy_(source.tensor)
        else:
            # 按矩形分块，转换到稀疏集合时也不必在主存展开整个棋盘。
            width = min(self.cols, 65536)
            height = max(1, 65536 // width)
            for y in range(0, self.rows, height):
                for x in range(0, self.cols, width):
                    h, w = min(height, self.rows - y), min(width, self.cols - x)
                    block = source.visible(y, x, h, w)
                    if self.tensor is not None:
                        import torch
                        self.tensor[y:y+h, x:x+w].copy_(torch.from_numpy(block))
                    elif self.array is not None:
                        self.array[y:y+h, x:x+w] = block
                    else:
                        ys, xs = block.nonzero()
                        self.cells.update(zip((ys + y).tolist(), (xs + x).tolist()))
        if self.tensor is not None:
            import torch
            torch.cuda.synchronize(self.tensor.device)
        self._population = len(source.cells) if source.dense() is None else source._population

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
        self._population = None

    def clear(self):
        if self.dense() is None:
            self.cells.clear()
        else:
            self.dense()[:] = 0
        self._population = 0

    def randomize(self):
        self._population = None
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
            if self._population is not None:
                self._population += 1 if self.dense()[y, x].item() else -1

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
        if self.dense() is None:
            return len(self.cells)
        if self._population is None:
            if self.tensor is not None:
                self._population = self.tensor.count_nonzero().item()
            else:
                self._population = int(np.count_nonzero(self.array))
        return self._population


def cuda_result(result):
    error, *values = result
    if int(error):
        raise RuntimeError(f"CUDA/OpenGL: {error.name}")
    return values[0] if values else None


class TextureView:
    """当前 Tk OpenGL 上下文中的纹理；CUDA 直接写入纹理的显存。"""
    def __init__(self):
        from cuda.bindings import runtime
        from OpenGL import GL
        from OpenGL.GL.shaders import compileProgram, compileShader

        self.gl, self.cuda = GL, runtime
        self.texture = self.resource = None
        self.shape = None
        vertex = """#version 330
        void main() {
            vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
            gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0);
        }"""
        fragment = """#version 330
        uniform usampler2D cells;
        uniform ivec2 origin;  // left and top edge, in OpenGL window coordinates
        uniform int cellSize;
        out vec4 color;
        void main() {
            ivec2 pixel = ivec2(gl_FragCoord.xy);
            ivec2 cell = ivec2(pixel.x - origin.x, origin.y - 1 - pixel.y) / cellSize;
            bool alive = texelFetch(cells, cell, 0).r != 0u;
            color = vec4((alive ? vec3(57,255,20) : vec3(16)) / 255.0, 1.0);
        }"""
        self.program = compileProgram(compileShader(vertex, GL.GL_VERTEX_SHADER),
                                      compileShader(fragment, GL.GL_FRAGMENT_SHADER))
        self.vao = GL.glGenVertexArrays(1)
        self.origin = GL.glGetUniformLocation(self.program, "origin")
        self.cell_size = GL.glGetUniformLocation(self.program, "cellSize")

    def release_texture(self):
        if self.resource is not None:
            cuda_result(self.cuda.cudaGraphicsUnregisterResource(self.resource))
            self.resource = None
        if self.texture is not None:
            self.gl.glDeleteTextures([self.texture])
            self.texture = None
        self.shape = None

    def close(self):
        self.release_texture()
        self.gl.glDeleteVertexArrays(1, [self.vao])
        self.gl.glDeleteProgram(self.program)

    def upload(self, cells):
        import torch
        gl, cuda = self.gl, self.cuda
        h, w = cells.shape
        if self.shape != (h, w):
            self.release_texture()
            self.texture = gl.glGenTextures(1)
            gl.glBindTexture(gl.GL_TEXTURE_2D, self.texture)
            for param in (gl.GL_TEXTURE_MIN_FILTER, gl.GL_TEXTURE_MAG_FILTER):
                gl.glTexParameteri(gl.GL_TEXTURE_2D, param, gl.GL_NEAREST)
            gl.glTexImage2D(gl.GL_TEXTURE_2D, 0, gl.GL_R8UI, w, h, 0,
                            gl.GL_RED_INTEGER, gl.GL_UNSIGNED_BYTE, None)
            flags = cuda.cudaGraphicsRegisterFlags.cudaGraphicsRegisterFlagsWriteDiscard
            self.resource = cuda_result(cuda.cudaGraphicsGLRegisterImage(
                int(self.texture), gl.GL_TEXTURE_2D, int(flags)))
            self.shape = (h, w)
        # 与 PyTorch 使用同一条流；切片指针包含视野偏移，行距仍是原棋盘的宽度。
        stream = torch.cuda.current_stream(cells.device).cuda_stream
        cuda_result(cuda.cudaGraphicsMapResources(1, self.resource, stream))
        try:
            array = cuda_result(cuda.cudaGraphicsSubResourceGetMappedArray(self.resource, 0, 0))
            cuda_result(cuda.cudaMemcpy2DToArrayAsync(
                array, 0, 0, cells.data_ptr(), cells.stride(0), w, h,
                cuda.cudaMemcpyKind.cudaMemcpyDeviceToDevice, stream))
        finally:
            cuda_result(cuda.cudaGraphicsUnmapResources(1, self.resource, stream))

    def render(self, grid, cw, ch, left, top, size):
        gl = self.gl
        gl.glClearColor(64/255, 64/255, 64/255, 1)
        gl.glClear(gl.GL_COLOR_BUFFER_BIT)
        x, y = max(0, left), max(0, top)
        right = min(grid.shape[1], left + (cw + size - 1) // size)
        bottom = min(grid.shape[0], top + (ch + size - 1) // size)
        if right <= x or bottom <= y:
            return
        self.upload(grid[y:bottom, x:right])
        ox, oy = (x - left) * size, (y - top) * size
        w = min(cw - ox, (right - x) * size)
        h = min(ch - oy, (bottom - y) * size)
        gl.glViewport(ox, ch - oy - h, w, h)
        gl.glUseProgram(self.program)
        gl.glUniform2i(self.origin, ox, ch - oy)
        gl.glUniform1i(self.cell_size, min(size, max(cw, ch)))
        gl.glBindTexture(gl.GL_TEXTURE_2D, self.texture)
        gl.glBindVertexArray(self.vao)
        gl.glDrawArrays(gl.GL_TRIANGLES, 0, 3)


class LifeApp:
    def __init__(self, root):
        self.root = root
        root.title("生命游戏 — CPU / NVIDIA GPU")
        root.geometry("1100x900")
        self.size, self.refresh, self.delay = 4, 1, 100
        self.left = self.top = self.generation = 0
        self.running = False
        self.frame_steps = 0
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
        self.gl_frame = self.texture_view = None
        self.gl_error = None
        self.count_board = None
        self.next_count = 0
        self.canvas.bind("<Configure>", self.draw)
        self.bind_mouse(self.canvas)
        root.protocol("WM_DELETE_WINDOW", self.close)

    def bind_mouse(self, widget):
        widget.bind("<Button-1>", self.paint)
        widget.bind("<B1-Motion>", self.paint)
        widget.bind("<ButtonRelease-1>", lambda _: setattr(self, "last_cell", None))
        widget.bind("<Button-3>", self.start_pan)
        widget.bind("<B3-Motion>", self.pan)

    def gpu_view(self):
        from pyopengltk import OpenGLFrame

        if self.gl_frame is None:
            frame = self.gl_frame = OpenGLFrame(self.canvas)
            # 映射后才创建上下文。使用游戏本身的刷新调度，避免第二个渲染循环。
            for event in ("<Map>", "<Expose>", "<Configure>"):
                frame.bind(event, self.draw)
            self.bind_mouse(frame)
        frame = self.gl_frame
        if not frame.winfo_manager():
            frame.place(x=0, y=0, relwidth=1, relheight=1)
        if not frame.winfo_ismapped():
            return
        if not frame.context_created:
            frame._wid = frame.winfo_id()
            frame.tkCreateContext()
            frame.context_created = True
        frame.tkMakeCurrent()
        if self.texture_view is None:
            self.texture_view = TextureView()
        self.texture_view.render(self.board.tensor, frame.winfo_width(), frame.winfo_height(),
                                 self.left, self.top, self.size)
        frame.tkSwapBuffers()

    def close_view(self):
        if self.texture_view is not None:
            self.gl_frame.tkMakeCurrent()
            self.texture_view.close()
            self.texture_view = None

    def close(self):
        self.stop()
        try:
            self.close_view()
        finally:
            self.root.destroy()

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
        rebuild = mode != old.boundary
        if mode != OPEN and (rows, cols) != (old.rows, old.cols):
            rebuild = True
        migrate = device != self.device and mode != OPEN
        if old.tensor is not None and device in (AUTO, GPU):
            migrate = False
        if rebuild or migrate:
            if rebuild and old.population() and not messagebox.askyesno("重建棋盘", "更改棋盘尺寸或边界将清空当前棋局，继续吗？"):
                return
            try:
                board = Board(rows, cols, mode, device)
                if not rebuild:
                    if board.backend == old.backend:
                        board = old
                    else:
                        board.copy_from(old)
            except (ValueError, MemoryError, RuntimeError, OverflowError) as exc:
                messagebox.showerror("无法建立棋盘", str(exc))
                return
            if rebuild:
                self.stop()
                self.frame_steps = 0
                self.generation = self.left = self.top = 0
            self.board = board
        else:
            old.rows, old.cols = rows, cols
        self.device = device
        if refresh != self.refresh:
            self.frame_steps = 0
        self.size, self.refresh = size, refresh
        self.draw()

    def draw(self, event=None):
        using_gl = self.board.tensor is not None and self.gl_error is None
        if using_gl:
            try:
                self.gpu_view()
            except Exception as exc:
                # 缺少可选包、桌面使用核显、远程桌面不支持互操作等情况。
                self.gl_error = str(exc) or type(exc).__name__
                using_gl = False
        if not using_gl:
            if self.gl_frame is not None and self.gl_frame.winfo_manager():
                try:
                    self.close_view()
                except Exception as exc:
                    self.gl_error = f"{self.gl_error or ''} {exc}".strip()
                    self.texture_view = None
                self.gl_frame.place_forget()
            self.draw_canvas()
        renderer = "OpenGL 直绘" if using_gl else "Pillow"
        if self.gl_error and self.board.tensor is not None:
            renderer += f"（直绘不可用：{self.gl_error}）"
        now = perf_counter()
        if (self.board is not self.count_board or self.board.tensor is None
                or not self.running or self.board._population is not None or now >= self.next_count):
            self.display_count = self.board.population()
            self.count_board = self.board
            self.next_count = now + 0.5
        self.status.config(text=f"{self.board.boundary} · {self.board.backend} · {renderer}   "
                                f"第 {self.generation} 代   存活 {self.display_count}   "
                                f"视野左上（行, 列）：{self.top}, {self.left}")

    def draw_canvas(self):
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
        if delay != self.delay and self.running and not self.frame_steps:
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
            self.draw()
        else:
            self.set_speed()
            self.running = True
            self.run_btn.config(text="暂停")
            self.timer = self.root.after(0, self.tick)

    def tick(self):
        self.timer = None
        self.advance()

    def queue_tick(self):
        self.timer = self.root.after(self.delay, self.tick)

    def advance(self):
        try:
            deadline = perf_counter() + 0.012
            steps = 0
            while True:
                self.board.step()
                self.generation += 1
                if not self.running:
                    break
                self.frame_steps += 1
                steps += 1
                if self.frame_steps >= self.refresh:
                    break
                if perf_counter() >= deadline or (self.board.tensor is not None and steps >= 8):
                    # 限制异步 CUDA 队列长度，避免暂停时还要等待大量已提交的代。
                    if self.board.tensor is not None:
                        import torch
                        torch.cuda.synchronize(self.board.tensor.device)
                    self.timer = self.root.after(1, self.tick)
                    return
            self.frame_steps = 0
            self.draw()
            if self.running:
                self.timer = self.root.after_idle(self.queue_tick)
        except (MemoryError, RuntimeError) as exc:
            self.stop()
            messagebox.showerror("演化失败", str(exc) or "内存不足")

    def single(self):
        self.stop()
        self.advance()

    def clear(self):
        self.board.clear()
        self.frame_steps = 0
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
        self.frame_steps = 0
        self.generation = 0
        self.draw()


if __name__ == "__main__":
    root = tk.Tk()
    LifeApp(root)
    root.mainloop()
