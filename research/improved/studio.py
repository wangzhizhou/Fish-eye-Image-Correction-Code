"""Desktop front end. Only the UI thread touches Tk; a single worker renders previews."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
from tkinter import ttk, filedialog
import cv2
from fisheye import parser, stitch, prepare, correct, read_image, write_image, _inputs


def process(paths, mode, fov, blend, width, dest, circle_text=''):
    circle = None
    if circle_text.strip():
        circle = list(map(float, circle_text.replace(',', ' ').split()))
        if len(circle) != 3:
            raise ValueError('Circle: CX CY R')
    if not paths:
        raise ValueError('Select photos / 请选择照片')
    if mode == 'Single':
        if len(paths) != 1:
            raise ValueError('Single: select one image')
        _inputs(paths, dest)
        im = read_image(paths[0])
        scale = min(1., 960/max(im.shape)) if width == 768 else 1.
        shot, _ = prepare(im, circle=circle, scale=scale)
        write_image(dest, correct(shot, fov=float(fov or 180)))
        return 'Single · LCCP'
    args = ['stitch', *map(str, paths), '--blend', blend, '--width', str(width), '-o', str(dest)]
    if circle:
        args.extend(['--circle', *map(str, circle)])
    if mode == 'Auto':
        args.append('--auto')
    else:
        if mode == 'Dual':
            args.append('--dual')
        if fov:
            args.extend(['--fov', fov])
    if width == 768:
        args.extend(['--scale', str(min(1., 1500/max(read_image(paths[0]).shape)))])
    result = stitch(parser().parse_args(args))
    return f"{result['lens']} · {result['fov_deg']:.2f}° · coverage {result['coverage']:.2%}"


def launch(smoke=False):
    root = tk.Tk()
    try:
        from tkinterdnd2 import TkinterDnD, DND_FILES
        TkinterDnD._require(root)
        drag = True
    except (ImportError, RuntimeError):
        drag = False
        if smoke and root.tk.call('tk', 'windowingsystem') == 'win32':
            raise
    root.title('Fisheye Studio 1.4 · 鱼眼校正与全景拼接')
    root.geometry('960x620')
    root.minsize(860, 520)
    bar = ttk.Frame(root, padding=12)
    bar.pack(fill='x')
    status = tk.StringVar(value='Open photos · 单图校正 / 多图拼接 / Auto 自动标定 / Dual 双鱼眼')
    mode, fov, blend, width = [tk.StringVar(value=v) for v in ('Matched', '', 'feather', '2048')]
    circle_text = tk.StringVar()
    circle_bar = ttk.Frame(root, padding=(14, 0, 14, 8))
    circle_bar.pack(fill='x')
    ttk.Label(circle_bar, text='Circle 圆心与半径  CX CY R').pack(side='left')
    ttk.Entry(circle_bar, textvariable=circle_text, width=24).pack(side='left', padx=8)
    ttk.Label(circle_bar, text='Original pixels per eye · 原始单镜头像素，留空自动检测').pack(side='left')
    files = []
    pool = ThreadPoolExecutor(max_workers=1)
    temp = TemporaryDirectory()
    preview = Path(temp.name)/'preview.png'
    pending = None
    busy = False
    revision = 0
    ttk.Label(root, textvariable=status, padding=10, wraplength=830).pack(side='bottom', fill='x')
    panel = tk.Label(root, bg='#112331', fg='#e0eeee', text='Drop photos here · 拖入图片' if drag else 'Open photos · 打开图片')
    panel.pack(expand=True, fill='both', padx=12)

    def submit(dest=None):
        nonlocal busy, pending
        pending = None
        if not files or busy:
            return
        busy = True
        export.config(state='disabled')
        token = revision
        status.set(f'{len(files)} photos · Processing / 处理中…')
        angle = fov.get().strip()
        if angle and mode.get() != 'Auto':
            try:
                if not 0 < float(angle) < 360:
                    raise ValueError
            except ValueError:
                busy = False
                export.config(state='normal')
                status.set('FOV: 0 < degrees < 360')
                return
        task = pool.submit(process, files.copy(), mode.get(), angle, blend.get(),
                           int(width.get()) if dest else 768, dest or preview, circle_text.get())

        def poll():
            nonlocal busy
            if not task.done():
                root.after(100, poll)
                return
            busy = False
            export.config(state='normal')
            try:
                info = task.result()
                if dest:
                    status.set(f'Saved · {dest}')
                elif token == revision:
                    photo = tk.PhotoImage(file=str(preview))
                    photo = photo.subsample(max(1, (photo.height()+459)//460))
                    panel.configure(image=photo, text='')
                    panel.photo = photo
                    status.set(f'{len(files)} photos · Preview / 预览 · {info}')
            except Exception as exc:
                panel.configure(image='', text='Check inputs · 请检查输入')
                status.set(str(exc))
            if token != revision:
                schedule()
        poll()

    def schedule(*_):
        nonlocal pending, revision
        revision += 1
        if pending:
            root.after_cancel(pending)
        pending = root.after(450, submit)

    def select(names):
        if names:
            files[:] = list(map(Path, names))
            mode.set('Single' if len(files)==1 else 'Matched')

    def save():
        if not files:
            return
        path = filedialog.asksaveasfilename(defaultextension='.png', filetypes=[('PNG','*.png')])
        if path:
            submit(Path(path))

    ttk.Button(bar, text='Open 打开', command=lambda: select(filedialog.askopenfilenames())).pack(side='left')
    for var, choices in [(mode, ['Single','Matched','Auto','Dual']), (blend, ['feather','multiband']), (width, ['1024','2048','4096'])]:
        ttk.Combobox(bar, textvariable=var, values=choices, width=11, state='readonly').pack(side='left', padx=4)
    ttk.Label(bar, text='FOV °').pack(side='left')
    ttk.Entry(bar, textvariable=fov, width=6).pack(side='left')
    export = ttk.Button(bar, text='Export 导出', command=save)
    export.pack(side='right')
    for var in (mode, blend, fov, circle_text):
        var.trace_add('write', schedule)
    if root.tk.call('tk', 'windowingsystem') == 'aqua':
        root.createcommand('::tk::mac::OpenDocument', lambda *names: select(names))
    if drag:
        panel.drop_target_register(DND_FILES)
        panel.dnd_bind('<<Drop>>', lambda e: select(root.tk.splitlist(e.data)))
    if smoke:
        root.after(200, root.destroy)
    root.mainloop()
    pool.shutdown(wait=True)
    temp.cleanup()
