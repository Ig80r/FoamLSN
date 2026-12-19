"""Optional in-process WGL renderer for Windows Tk views (no extra Python packages)."""
import ctypes as ct
from ctypes import wintypes as wt
import math
import os
from .frontend import widgets as tk, QT, WidgetError
from array import array
from dataclasses import dataclass


@dataclass(frozen=True)
class Instances:
    """(local triangles, world translation, object ID) for the geometry editor."""
    rows: tuple


class GPUUnavailable(RuntimeError):
    pass


class PixelFormat(ct.Structure):
    _fields_ = [("nSize",wt.WORD),("nVersion",wt.WORD),("dwFlags",wt.DWORD),
                *[(name,ct.c_ubyte) for name in ("iPixelType","cColorBits","cRedBits","cRedShift",
                  "cGreenBits","cGreenShift","cBlueBits","cBlueShift","cAlphaBits","cAlphaShift",
                  "cAccumBits","cAccumRedBits","cAccumGreenBits","cAccumBlueBits","cAccumAlphaBits",
                  "cDepthBits","cStencilBits","cAuxBuffers","iLayerType","bReserved")],
                ("dwLayerMask",wt.DWORD),("dwVisibleMask",wt.DWORD),("dwDamageMask",wt.DWORD)]


def bind(lib,name,result,args):
    method=getattr(lib,name);method.restype=result;method.argtypes=args
    return method


def try_gpu(canvas):
    renderer = os.environ.get("FOAMLSN_RENDERER", "auto").strip().lower()
    if os.name != "nt" or renderer not in ("opengl", "auto"):
        return None
    if not getattr(canvas,"_gpu_attempted",False):
        canvas._gpu_attempted=True
        canvas.gpu=None
        try:
            canvas.gpu=OpenGLView(canvas)
        except (OSError,AttributeError,GPUUnavailable,WidgetError) as error:
            canvas.gpu_error=str(error)
    return getattr(canvas,"gpu",None)


class OpenGLView:
    """Retained geometry in OpenGL display lists; only the camera changes on drag."""
    def __init__(self,owner):
        self.owner=owner
        self.frame=tk.RenderTarget(owner) if QT else tk.Frame(owner,bd=0,highlightthickness=0,background="#151b1a")
        self.dc=self.context=None
        self._closing=False
        self.visible=True
        self.rgb_cache={}
        self.line_cache={};self.line_id_cache={};self.clip=None
        self.scene_key=None;self.surface=None;self.normal_list=self.pick_list=self.font_list=0
        self._compiled_xyz=self._compiled_normals=None;self._compiled_tri_count=0
        # Tk can paint over the first swap as the native child becomes
        # visible. Request another frame after the map or paint event.
        self._paint_job = None
        for sequence in ("<Map>", "<Expose>", "<Configure>"):
            self.frame.bind(sequence, self._surface_changed)
        self.frame.place(x=0,y=0,relwidth=1,relheight=1)
        if not QT:
            self.frame.update_idletasks()
        try:
            self._initialize()
        except Exception:
            self.close()
            raise
        self.frame.bind("<Destroy>",lambda event:self.close() if event.widget is self.frame else None)
        sequences=("<ButtonPress-1>","<ButtonRelease-1>","<B1-Motion>",
                   "<ButtonPress-2>","<ButtonRelease-2>","<B2-Motion>",
                   "<ButtonPress-3>","<ButtonRelease-3>","<B3-Motion>","<Motion>","<MouseWheel>","<Leave>")
        for sequence in sequences:
            self.frame.bind(sequence,lambda event,s=sequence:self._forward(s,event))

    def _surface_changed(self, event):
        if self._closing:
            return
        self.owner.schedule()
        # Tk can erase the newly mapped WGL child after the first swap.
        # Coalesce expose bursts and repaint once after the native resize.
        if self._paint_job is not None:
            self.frame.after_cancel(self._paint_job)
        self._paint_job = self.frame.after(48, self._paint_ready)

    def _paint_ready(self):
        self._paint_job = None
        if not self._closing and self.frame.winfo_viewable():
            self.owner.schedule()

    def _forward(self,sequence,event):
        values={"x":event.x,"y":event.y,"rootx":event.x_root,"rooty":event.y_root,"state":event.state}
        if sequence=="<MouseWheel>":values["delta"]=event.delta
        self.owner.event_generate(sequence,**values)

    def _initialize(self):
        self.user=ct.WinDLL("user32",use_last_error=True)
        self.gdi=ct.WinDLL("gdi32",use_last_error=True)
        self.gl=ct.WinDLL("opengl32",use_last_error=True)
        self.get_dc=bind(self.user,"GetDC",ct.c_void_p,[ct.c_void_p])
        self.release_dc=bind(self.user,"ReleaseDC",ct.c_int,[ct.c_void_p,ct.c_void_p])
        self.choose=bind(self.gdi,"ChoosePixelFormat",ct.c_int,[ct.c_void_p,ct.POINTER(PixelFormat)])
        self.set_format=bind(self.gdi,"SetPixelFormat",wt.BOOL,[ct.c_void_p,ct.c_int,ct.POINTER(PixelFormat)])
        self.swap=bind(self.gdi,"SwapBuffers",wt.BOOL,[ct.c_void_p])
        self.create=bind(self.gl,"wglCreateContext",ct.c_void_p,[ct.c_void_p])
        self.make_current=bind(self.gl,"wglMakeCurrent",wt.BOOL,[ct.c_void_p,ct.c_void_p])
        self.delete_context=bind(self.gl,"wglDeleteContext",wt.BOOL,[ct.c_void_p])
        self.hwnd=self.frame.winfo_id();self.dc=self.get_dc(self.hwnd)
        p=PixelFormat();p.nSize=ct.sizeof(p);p.nVersion=1;p.dwFlags=0x25
        p.cColorBits=24;p.cDepthBits=24;p.cStencilBits=8
        choice=self.choose(self.dc,ct.byref(p))
        if not choice or not self.set_format(self.dc,choice,ct.byref(p)):
            raise GPUUnavailable("O Windows não disponibilizou um formato OpenGL para esta janela.")
        self.context=self.create(self.dc)
        if not self.context or not self.make_current(self.dc,self.context):
            raise GPUUnavailable("Não foi possível criar um contexto OpenGL.")
        signatures={
          "glGetString":(ct.c_char_p,[ct.c_uint]),"glEnable":(None,[ct.c_uint]),"glDisable":(None,[ct.c_uint]),
          "glViewport":(None,[ct.c_int]*4),"glClearColor":(None,[ct.c_float]*4),"glClear":(None,[ct.c_uint]),
          "glBlendFunc":(None,[ct.c_uint,ct.c_uint]),
          "glPushMatrix":(None,[]),"glPopMatrix":(None,[]),"glTranslated":(None,[ct.c_double]*3),
          "glNormal3f":(None,[ct.c_float]*3),"glColor3ub":(None,[ct.c_ubyte]*3),
          "glMatrixMode":(None,[ct.c_uint]),"glLoadIdentity":(None,[]),"glOrtho":(None,[ct.c_double]*6),
          "glLoadMatrixd":(None,[ct.POINTER(ct.c_double)]),"glGenLists":(ct.c_uint,[ct.c_int]),
          "glDeleteLists":(None,[ct.c_uint,ct.c_int]),"glNewList":(None,[ct.c_uint,ct.c_uint]),
          "glEndList":(None,[]),"glCallList":(None,[ct.c_uint]),
          "glEnableClientState":(None,[ct.c_uint]),"glDisableClientState":(None,[ct.c_uint]),
          "glVertexPointer":(None,[ct.c_int,ct.c_uint,ct.c_int,ct.c_void_p]),
          "glNormalPointer":(None,[ct.c_uint,ct.c_int,ct.c_void_p]),
          "glColorPointer":(None,[ct.c_int,ct.c_uint,ct.c_int,ct.c_void_p]),
          "glDrawArrays":(None,[ct.c_uint,ct.c_int,ct.c_int]),"glDepthFunc":(None,[ct.c_uint]),
          "glDepthMask":(None,[ct.c_ubyte]),"glScissor":(None,[ct.c_int]*4),
          "glPolygonMode":(None,[ct.c_uint,ct.c_uint]),"glPolygonOffset":(None,[ct.c_float]*2),
          "glColor3f":(None,[ct.c_float]*3),"glBegin":(None,[ct.c_uint]),"glEnd":(None,[]),
          "glVertex2f":(None,[ct.c_float]*2),"glVertex3f":(None,[ct.c_float]*3),
          "glLineWidth":(None,[ct.c_float]),"glLightfv":(None,[ct.c_uint,ct.c_uint,ct.POINTER(ct.c_float)]),
          "glColorMaterial":(None,[ct.c_uint,ct.c_uint]),"glLightModeli":(None,[ct.c_uint,ct.c_int]),
          "glReadPixels":(None,[ct.c_int]*4+[ct.c_uint,ct.c_uint,ct.c_void_p]),
          "glReadBuffer":(None,[ct.c_uint]),"glPixelStorei":(None,[ct.c_uint,ct.c_int]),
          "glRasterPos2f":(None,[ct.c_float]*2),"glListBase":(None,[ct.c_uint]),
          "glCallLists":(None,[ct.c_int,ct.c_uint,ct.c_char_p]),
        }
        for name,(result,args) in signatures.items():setattr(self,name,bind(self.gl,name,result,args))
        vendor=self.glGetString(0x1f00).decode(errors="replace")
        device=self.glGetString(0x1f01).decode(errors="replace")
        version=self.glGetString(0x1f02).decode(errors="replace")
        if "gdi generic" in device.lower() or "llvmpipe" in device.lower():
            raise GPUUnavailable(f"O contexto disponível é de software: {device}.")
        self.info=f"{vendor} · {device} · OpenGL {version}"
        self.glDepthFunc(0x0203);self.glEnable(0x0b71);self.glEnable(0x0ba1)
        self.glColorMaterial(0x0408,0x1602);self.glEnable(0x0b57)
        self.glLightModeli(0x0b52,1)
        for parameter,values in ((0x1200,(.5,.5,.5,1)),(0x1201,(.5,.5,.5,1)),(0x1203,(.3,.5,1,0))):
            self.glLightfv(0x4000,parameter,(ct.c_float*4)(*values))
        self.glEnable(0x4000)
        # Bitmap fonts are cached in the same OpenGL context, for the Tk HUD/handles.
        self.font_list=self.glGenLists(256)
        stock=bind(self.gdi,"GetStockObject",ct.c_void_p,[ct.c_int])
        select=bind(self.gdi,"SelectObject",ct.c_void_p,[ct.c_void_p,ct.c_void_p])
        previous=select(self.dc,stock(17))
        use_font=bind(self.gl,"wglUseFontBitmapsW",wt.BOOL,[ct.c_void_p,wt.DWORD,wt.DWORD,wt.DWORD])
        if not use_font(self.dc,0,256,self.font_list):
            self.glDeleteLists(self.font_list,256);self.font_list=0
        select(self.dc,previous)

    def show(self):
        if not self.visible:
            self.frame.place(x=0,y=0,relwidth=1,relheight=1)
            self.visible=True

    def hide(self):
        if self.visible:
            self.frame.place_forget()
            self.visible=False

    def _shape_list(self, triangles):
        tag = self.glGenLists(1)
        self.glNewList(tag, 0x1300)
        self.glBegin(0x0004)
        for a, b, c in triangles:
            x, y, z = b[0]-a[0], b[1]-a[1], b[2]-a[2]
            u, v, w = c[0]-a[0], c[1]-a[1], c[2]-a[2]
            nx, ny, nz = y*w-z*v, z*u-x*w, x*v-y*u
            length = math.hypot(nx, ny, nz)
            if length:
                self.glNormal3f(nx/length, ny/length, nz/length)
                self.glVertex3f(*a)
                self.glVertex3f(*b)
                self.glVertex3f(*c)
        self.glEnd()
        self.glEndList()
        return tag

    def _compile_instances(self, rows, colors):
        # Retain local shapes across translations and selection changes. A clipped
        # periodic image has its own triangles but still picks the original ID.
        old = getattr(self, "_shape_lists", {})
        current = {}
        for triangles, _, _ in rows:
            key = id(triangles)
            if key not in current:
                current[key] = old.get(key) or (triangles, self._shape_list(triangles))
        for name in ("normal_list", "pick_list"):
            tag = getattr(self, name)
            if tag:
                self.glDeleteLists(tag, 1)
            tag = self.glGenLists(1) if rows else 0
            setattr(self, name, tag)
            if tag:
                self.glNewList(tag, 0x1300)
                for triangles, position, index in rows:
                    if name == "pick_list":
                        label = index + 1
                        self.glColor3ub(label & 255, (label >> 8) & 255, (label >> 16) & 255)
                    else:
                        self.glColor3ub(*colors[index*3:index*3+3])
                    self.glPushMatrix()
                    self.glTranslated(*position)
                    self.glCallList(current[id(triangles)][1])
                    self.glPopMatrix()
                self.glEndList()
        for key in old.keys() - current.keys():
            self.glDeleteLists(old[key][1], 1)
        self._shape_lists = current

    def _compile(self,surface,colors,vertex_rgb=None):
        key=(id(surface),colors,vertex_rgb)
        if key==self.scene_key:return
        prev_surface_id=self.scene_key[0] if self.scene_key is not None else None
        self.scene_key=key;self.surface=surface
        if isinstance(surface, Instances):
            self._compile_instances(surface.rows, colors)
            return
        if getattr(self, "_shape_lists", None):
            for _, tag in self._shape_lists.values():
                self.glDeleteLists(tag, 1)
            self._shape_lists.clear()
        # A planar preview can contain only edges. Its camera and line pass
        # still run, but there are no triangle buffers or lists to compile.
        if not surface.triangles:
            for name in ("normal_list","pick_list"):
                value=getattr(self,name)
                if value:
                    self.glDeleteLists(value, 1)
                    setattr(self, name, 0)
            self._compiled_xyz=self._compiled_normals=None
            self._compiled_tri_count=0
            return
        if prev_surface_id==id(surface) and getattr(self,"_compiled_xyz",None) is not None and getattr(self,"pick_list",0):
            if self.normal_list:
                self.glDeleteLists(self.normal_list,1)
                self.normal_list=0
            rgb=bytearray()
            if vertex_rgb is None:
                for label in surface.labels:
                    rgb.extend(colors[3*label:3*label+3]*3)
            else:
                for triangle in surface.triangles:
                    for i in triangle:
                        rgb.extend(vertex_rgb[3*i:3*i+3])
            self.glEnableClientState(0x8074);self.glEnableClientState(0x8075);self.glEnableClientState(0x8076)
            self.glVertexPointer(3,0x1406,0,self._compiled_xyz);self.glNormalPointer(0x1406,0,self._compiled_normals)
            color_data=(ct.c_ubyte*len(rgb)).from_buffer(rgb)
            self.glColorPointer(3,0x1401,0,color_data)
            tag=self.glGenLists(1);self.normal_list=tag
            self.glNewList(tag,0x1300)
            self.glDrawArrays(0x0004,0,self._compiled_tri_count*3)
            self.glEndList()
            self.glDisableClientState(0x8074);self.glDisableClientState(0x8075);self.glDisableClientState(0x8076)
            return
        for name in ("normal_list","pick_list"):
            value=getattr(self,name)
            if value:
                self.glDeleteLists(value, 1)
                setattr(self, name, 0)
        xyz=array("f");normals=array("f");rgb=bytearray();pick=bytearray()
        for triangle,label in zip(surface.triangles,surface.labels):
            a,b,c=(surface.points[i] for i in triangle)
            u,v=tuple(y-x for x,y in zip(a,b)),tuple(y-x for x,y in zip(a,c))
            n=tuple(u[(k+1)%3]*v[(k+2)%3]-u[(k+2)%3]*v[(k+1)%3] for k in range(3))
            length=math.hypot(*n)
            n=tuple(x/length for x in n) if length else (0,0,1)
            shade=colors[3*label:3*label+3]
            identity=(label+1)&0xffffff
            code=bytes((identity&255,(identity>>8)&255,(identity>>16)&255))
            for i,point in zip(triangle,(a,b,c)):
                xyz.extend(point)
                normals.extend(n)
                rgb.extend(shade if vertex_rgb is None else vertex_rgb[3*i:3*i+3])
                pick.extend(code)
        positions=(ct.c_float*len(xyz)).from_buffer(xyz)
        directions=(ct.c_float*len(normals)).from_buffer(normals)
        self._compiled_xyz=positions;self._compiled_normals=directions;self._compiled_tri_count=len(surface.triangles)
        self.glEnableClientState(0x8074);self.glEnableClientState(0x8075);self.glEnableClientState(0x8076)
        self.glVertexPointer(3,0x1406,0,positions);self.glNormalPointer(0x1406,0,directions)
        for name,values in (("normal_list",rgb),("pick_list",pick)):
            color_data=(ct.c_ubyte*len(values)).from_buffer(values)
            self.glColorPointer(3,0x1401,0,color_data)
            tag=self.glGenLists(1);setattr(self,name,tag)
            self.glNewList(tag,0x1300)
            self.glDrawArrays(0x0004,0,len(surface.triangles)*3)
            self.glEndList()
        self.glDisableClientState(0x8074);self.glDisableClientState(0x8075);self.glDisableClientState(0x8076)

    def _camera(self,width,height,bounds,angle,elevation,scale,offset):
        low,high=bounds;cx,cy,cz=((a+b)/2 for a,b in zip(low,high))
        a,b=math.cos(angle),math.sin(angle);c,d=math.cos(elevation),math.sin(elevation)
        ox,oy=offset
        self.glViewport(0,0,width,height);self.glMatrixMode(0x1701);self.glLoadIdentity()
        extent=max(1.,math.dist(low,high)*scale*2)
        self.glOrtho(0,width,0,height,-extent,extent)
        self.glMatrixMode(0x1700)
        matrix=(a*scale,-b*d*scale,b*c*scale,0,
                b*scale,a*d*scale,-a*c*scale,0,
                0,c*scale,d*scale,0,
                ox-(a*cx+b*cy)*scale,height-oy-(-b*d*cx+a*d*cy+c*cz)*scale,
                -(b*c*cx-a*c*cy+d*cz)*scale,1)
        self.glLoadMatrixd((ct.c_double*16)(*matrix))

    def render(self,surface,colors,width,height,bounds,angle,elevation,scale,offset,background,wire=False,shaded=True,clip=None,vertex_rgb=None):
        if not self.make_current(self.dc,self.context):raise GPUUnavailable("O contexto OpenGL foi perdido.")
        self.show();self._compile(surface,colors,vertex_rgb)
        self.scene=(surface,colors,width,height,bounds,angle,elevation,scale,offset,background,wire,shaded)
        self.clip=clip
        self.glDisable(0x0c11);self.glDepthMask(1)
        self.glClearColor(*(value/255 for value in background),1)
        self.glClear(0x4000|0x0100);self.glEnable(0x0b71);self.glDisable(0x0b50)
        self._camera(width,height,bounds,angle,elevation,scale,offset)
        if shaded:self.glEnable(0x0b50)
        if clip:
            x0,y0,x1,y1=clip
            self.glEnable(0x0c11);self.glScissor(int(x0),height-int(y1),int(x1-x0),int(y1-y0))
        if self.normal_list:
            self.glEnable(0x8037);self.glPolygonOffset(1,1)
            self.glPolygonMode(0x0408,0x1b02);self.glCallList(self.normal_list)
            self.glDisable(0x8037)
            if wire:
                self.glDisable(0x0b50)
                self.glPolygonMode(0x0408,0x1b01);self.glCallList(self.normal_list)
                self.glPolygonMode(0x0408,0x1b02)

    def world_lines(self,layers):
        """Draw retained world-space edges against the opaque scene depth buffer."""
        self.glEnable(0x0b71);self.glDisable(0x0b50);self.glDepthMask(0)
        if isinstance(layers, tuple) and layers is getattr(self, "_last_layers", None):
            for paths,color,width in layers:
                entry = self.line_id_cache.get((id(paths),color,width))
                if entry:
                    self._color(color)
                    self.glLineWidth(width)
                    self.glCallList(entry[2])
            self.glDepthMask(1)
            return
        self._last_layers = layers if isinstance(layers, tuple) else None
        retained={}
        id_cache=getattr(self,"line_id_cache",None)
        if id_cache is None:
            id_cache=self.line_id_cache={}
        retained_ids={}
        for paths,color,width in layers:
            if not paths:continue
            id_key=(id(paths),color,width)
            cached=id_cache.get(id_key)
            if cached is not None and cached[0] is paths:
                content_key,tag=cached[1],cached[2]
            else:
                content_key=(paths if isinstance(paths,tuple) else tuple(paths),color,width)
                previous = self.line_cache.get(content_key)
                tag = previous[1] if previous else None
                if tag is None:
                    xyz=array("f",(v for path in paths for a,b in zip(path,path[1:]) for p in (a,b) for v in p))
                    if not xyz:continue
                    vertices=(ct.c_float*len(xyz)).from_buffer(xyz)
                    tag=self.glGenLists(1)
                    self.glEnableClientState(0x8074);self.glVertexPointer(3,0x1406,0,vertices)
                    self.glNewList(tag,0x1300);self.glDrawArrays(0x0001,0,len(xyz)//3);self.glEndList()
                    self.glDisableClientState(0x8074)
            retained[content_key]=(paths, tag)
            retained_ids[id_key]=(paths,content_key,tag)
            self._color(color);self.glLineWidth(width);self.glCallList(tag)
        for key, (_, tag) in self.line_cache.items():
            if key not in retained:self.glDeleteLists(tag,1)
        self.line_cache=retained
        self.line_id_cache=retained_ids
        self.glDepthMask(1)

    def pick(self,x,y):
        if self.scene is None or not self.pick_list:return -1
        _,_,width,height,bounds,angle,elevation,scale,offset,_,_,_=self.scene
        if not 0<=x<width or not 0<=y<height:return -1
        if self.clip and not (self.clip[0]<=x<self.clip[2] and self.clip[1]<=y<self.clip[3]):return -1
        self.make_current(self.dc,self.context)
        self.glDisable(0x0c11);self.glDepthMask(1)
        self.glClearColor(0,0,0,1);self.glClear(0x4000|0x0100)
        self.glDisable(0x0b50);self.glDisable(0x0bd0);self.glEnable(0x0b71)
        self._camera(width,height,bounds,angle,elevation,scale,offset)
        self.glPolygonMode(0x0408,0x1b02);self.glCallList(self.pick_list)
        pixel=(ct.c_ubyte*3)();self.glReadBuffer(0x0405);self.glPixelStorei(0x0d05,1)
        self.glReadPixels(int(x),height-1-int(y),1,1,0x1907,0x1401,pixel)
        index=int(pixel[0])+(int(pixel[1])<<8)+(int(pixel[2])<<16)-1
        # Restore the normal back-buffer; picking never swaps an ID image onscreen.
        self.owner.schedule()
        return index

    def draw_arrows(self, vertices, colors, outlines, line_width=None):
        """One screen-space submission instead of a Tk item per shaft and head."""
        width, height = self.owner.winfo_width(), self.owner.winfo_height()
        self.glDisable(0x0c11)
        self.glDisable(0x0b71)
        self.glDisable(0x0b50)
        self.glMatrixMode(0x1701)
        self.glLoadIdentity()
        self.glOrtho(0,width,height,0,-1,1)
        self.glMatrixMode(0x1700)
        self.glLoadIdentity()
        coords = (ct.c_float*len(vertices)).from_buffer(vertices)
        rgb = (ct.c_ubyte*len(colors)).from_buffer(colors)
        self.glEnableClientState(0x8074)
        self.glEnableClientState(0x8076)
        self.glVertexPointer(2,0x1406,0,coords)
        if outlines:
            # Distinguish glyphs colored by the scalar displayed directly underneath.
            border = (ct.c_ubyte*len(outlines)).from_buffer(outlines)
            self.glColorPointer(3,0x1401,0,border)
            for x,y in ((1,0),(-1,0),(0,1),(0,-1)):
                self.glLoadIdentity()
                self.glTranslated(x,y,0)
                self.glDrawArrays(0x0004,0,len(vertices)//2)
            self.glLoadIdentity()
        if self.clip is not None:
            # Planar fluid fragments have depth ~0.5, holes retain clear depth 1.
            self.glEnable(0x0b71)
            self.glDepthMask(0)
            self.glDepthFunc(0x0204)
            self.glTranslated(0,0,-.5)
        if line_width:
            self.glEnable(0x0be2)
            self.glBlendFunc(0x0302,0x0303)
            self.glEnable(0x0b20)
            self.glLineWidth(line_width)
            self.glColorPointer(4,0x1401,0,rgb)
            self.glDrawArrays(0x0001,0,len(vertices)//2)
            self.glDisable(0x0b20)
            self.glDisable(0x0be2)
            self.glLineWidth(1)
        else:
            self.glColorPointer(3,0x1401,0,rgb)
            self.glDrawArrays(0x0004,0,len(vertices)//2)
        if self.clip is not None:
            self.glDepthFunc(0x0203)
            self.glDepthMask(1)
            self.glDisable(0x0b71)
        self.glDisableClientState(0x8076)
        self.glDisableClientState(0x8074)

    def present(self):
        """Replay only the small Tk HUD/handle overlay; mesh stays on GPU."""
        if not self.frame.winfo_ismapped():
            return
        width,height=self.owner.winfo_width(),self.owner.winfo_height()
        self.glDisable(0x0c11);self.glDisable(0x0b71);self.glDisable(0x0b50)
        self.glMatrixMode(0x1701);self.glLoadIdentity();self.glOrtho(0,width,0,height,-1,1)
        self.glMatrixMode(0x1700);self.glLoadIdentity()
        for item in self.owner.find_all():
            kind=self.owner.type(item)
            if kind=="image" or "world" in self.owner.gettags(item) or self.owner.itemcget(item,"state")=="hidden":continue
            coords=self.owner.coords(item)
            fill=self.owner.itemcget(item,"fill")
            if kind=="text":
                if not self.font_list or not fill:continue
                self._color(fill)
                bbox=self.owner.bbox(item)
                if not bbox:continue
                self.glListBase(self.font_list)
                for line,text in enumerate(self.owner.itemcget(item,"text").splitlines()):
                    self.glRasterPos2f(bbox[0]+1,height-bbox[1]-13-line*15)
                    data=text.encode("latin1",errors="replace");self.glCallLists(len(data),0x1401,data)
            elif kind=="line" and fill:
                self._color(fill);self.glLineWidth(float(self.owner.itemcget(item,"width")))
                self.glBegin(0x0003)
                for x,y in zip(coords[::2],coords[1::2]):self.glVertex2f(x,height-y)
                self.glEnd()
            elif kind=="polygon" and fill:
                self._color(fill);self.glBegin(0x0009)
                for x,y in zip(coords[::2],coords[1::2]):self.glVertex2f(x,height-y)
                self.glEnd()
            elif kind in ("rectangle","oval") and len(coords)==4:
                x0,y0,x1,y1=coords
                points=([(x0,y0),(x1,y0),(x1,y1),(x0,y1)] if kind=="rectangle" else
                        [((x0+x1)/2+(x1-x0)/2*math.cos(i*math.tau/24),(y0+y1)/2+(y1-y0)/2*math.sin(i*math.tau/24)) for i in range(24)])
                if fill:
                    self._color(fill);self.glBegin(0x0009)
                    for x,y in points:self.glVertex2f(x,height-y)
                    self.glEnd()
                outline=self.owner.itemcget(item,"outline")
                if outline:
                    self._color(outline);self.glBegin(0x0002)
                    for x,y in points:self.glVertex2f(x,height-y)
                    self.glEnd()
        if QT or getattr(self.owner, "exporting", False):
            pixels = ct.create_string_buffer(width*height*3)
            self.glReadBuffer(0x0405)
            self.glPixelStorei(0x0d05, 1)
            self.glReadPixels(0, 0, width, height, 0x1907, 0x1401, pixels)
            stride = width*3
            rgb = b"".join(pixels[i:i+stride] for i in range(len(pixels)-stride,-1,-stride))
            if QT:
                self.owner.frame_rgb = (width, height, rgb)
                self.owner.revision += 1
            if getattr(self.owner, "exporting", False):
                self.owner.export_rgb = rgb
        self.swap(self.dc)

    def _rgb(self,value):
        if value not in self.rgb_cache:
            self.rgb_cache[value]=tuple(v/65535 for v in self.owner.winfo_rgb(value))
        return self.rgb_cache[value]

    def _color(self,value):
        self.glColor3f(*self._rgb(value))

    def close(self):
        if self._closing:return
        self._closing=True
        if self._paint_job is not None:
            self.frame.after_cancel(self._paint_job)
            self._paint_job = None
        if self.context:
            self.make_current(None,None);self.delete_context(self.context);self.context=None
        if self.dc:
            self.release_dc(self.hwnd,self.dc);self.dc=None
        if self.frame.winfo_exists():
            self.frame.destroy()
