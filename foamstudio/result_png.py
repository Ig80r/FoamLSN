"""Capture the result canvas only, using Tk's built-in PNG encoder."""

import ctypes as ct
import sys
from .frontend import widgets as tk, QT, WidgetError
from .frontend import filedialog, messagebox


def _bgrx(data):
    rgb = bytearray(len(data)//4*3)
    rgb[0::3], rgb[1::3], rgb[2::3] = data[2::4], data[1::4], data[0::4]
    return rgb


def _windows(hwnd, w, h):
    from ctypes.wintypes import DWORD, HANDLE, BOOL, INT
    user, gdi = ct.windll.user32, ct.windll.gdi32

    def bind(lib, name, result, *args):
        return ct.WINFUNCTYPE(result, *args)((name, lib))

    dc = bind(user,"GetDC",HANDLE,HANDLE)(hwnd)
    mem = bitmap = old = None
    select = bind(gdi,"SelectObject",HANDLE,HANDLE,HANDLE)
    try:
        mem = bind(gdi,"CreateCompatibleDC",HANDLE,HANDLE)(dc)
        bitmap = bind(gdi,"CreateCompatibleBitmap",HANDLE,HANDLE,INT,INT)(dc,w,h)
        old = select(mem,bitmap)
        copy = bind(gdi,"BitBlt",BOOL,HANDLE,INT,INT,INT,INT,HANDLE,INT,INT,DWORD)
        if not old or not copy(mem,0,0,w,h,dc,0,0,0x00CC0020):
            raise OSError("Falha ao capturar o painel.")
        select(mem,old)
        old = None
        header = (DWORD*10)(40,w,-h,1+(32<<16))
        data = ct.create_string_buffer(w*h*4)
        read = bind(gdi,"GetDIBits",INT,HANDLE,HANDLE,INT,INT,HANDLE,HANDLE,INT)
        if read(mem,bitmap,0,h,data,header,0) != h:
            raise OSError("Falha ao ler a imagem.")
        return _bgrx(data.raw)
    finally:
        if old:
            select(mem,old)
        if bitmap:
            bind(gdi,"DeleteObject",BOOL,HANDLE)(bitmap)
        if mem:
            bind(gdi,"DeleteDC",BOOL,HANDLE)(mem)
        bind(user,"ReleaseDC",INT,HANDLE,HANDLE)(hwnd,dc)


def _x11(window, w, h):
    class Image(ct.Structure):
        _fields_ = [(name, ct.c_int) for name in ("width","height","offset","format")] + [
            ("data",ct.c_void_p)] + [(name,ct.c_int) for name in
            ("order","unit","bit_order","pad","depth","stride","bits")] + [
            (name,ct.c_ulong) for name in ("red","green","blue")]
    lib = ct.CDLL("libX11.so.6")
    lib.XOpenDisplay.argtypes = [ct.c_char_p]
    lib.XOpenDisplay.restype = ct.c_void_p
    lib.XCloseDisplay.argtypes = [ct.c_void_p]
    lib.XGetImage.argtypes = [ct.c_void_p,ct.c_ulong,ct.c_int,ct.c_int,ct.c_uint,ct.c_uint,ct.c_ulong,ct.c_int]
    lib.XGetImage.restype = ct.POINTER(Image)
    lib.XDestroyImage.argtypes = [ct.POINTER(Image)]
    display = lib.XOpenDisplay(None)
    if not display:
        raise OSError("Display X11 indisponível.")
    image = None
    try:
        image = lib.XGetImage(display,window,0,0,w,h,~0,2)
        if not image:
            raise OSError("Falha ao ler o painel.")
        info = image.contents
        if (info.order,info.bits,info.stride,info.red,info.green,info.blue) != (0,32,w*4,0xff0000,0xff00,255):
            raise OSError("Formato de cor do display incompatível.")
        return _bgrx(ct.string_at(info.data,w*h*4))
    finally:
        if image:
            lib.XDestroyImage(image)
        lib.XCloseDisplay(display)


def capture(view):
    view.pause()
    canvas = view.volume if view.volume_mode else view.canvas
    if not QT:
        canvas.update_idletasks()
    w,h = canvas.winfo_width(),canvas.winfo_height()
    if not view.values or not canvas.winfo_viewable() or w < 210 or h < 150:
        raise ValueError("Abra um resultado e deixe o painel visível.")
    canvas.exporting = True
    canvas.export_rgb = None
    try:
        view.redraw()
        if view.volume_mode:
            canvas.redraw()
        if not QT:
            canvas.update_idletasks()
        rgb = canvas.export_rgb
        if rgb is None and hasattr(canvas, "scene_rgb"):
            rgb = canvas.scene_rgb(w, h)
        if rgb is None and QT:
            raise ValueError("O painel Qt ainda não está pronto para exportar.")
        if rgb is None:
            if sys.platform == "win32":
                rgb = _windows(canvas.winfo_id(), w,h)
            elif canvas.tk.call("tk","windowingsystem") == "x11":
                x, y = canvas.winfo_rootx(), canvas.winfo_rooty()
                if x < 0 or y < 0 or x+w > canvas.winfo_screenwidth() or y+h > canvas.winfo_screenheight():
                    raise ValueError("Deixe todo o painel de resultados dentro da tela.")
                rgb = _x11(canvas.winfo_id(), w,h)
            else:
                raise OSError("Exportação disponível no Windows e Linux com X11.")
        ppm = f"P6\n{w} {h}\n255\n".encode() + rgb
        return tk.PhotoImage(master=canvas, data=ppm, format="PPM")
    finally:
        canvas.exporting = False
        canvas.export_rgb = None
        view.redraw()


def export_png(view):
    try:
        image = capture(view)
        path = filedialog.asksaveasfilename(parent=view, title="Exportar imagem dos resultados",
            defaultextension=".png", filetypes=[("Imagem PNG","*.png")], initialfile="resultado.png")
        if path:
            image.write(path, format="png")
    except (OSError, ValueError, WidgetError) as error:
        messagebox.showerror("Exportar PNG",str(error),parent=view)
