"""Bounded undo history; a mouse drag or a nested operation is one action."""
from contextlib import contextmanager
from copy import deepcopy
from functools import wraps

GEOMETRY_FIELDS = {"name","mode","length","height","depth","method","nx","ny","nz",
                   "gx","gy","gz","refinement","refine_band","radial_cells","radial_grading",
                   "gmsh_size","gmsh_wall_size","gmsh_algorithm"}


class UndoHistory:
    def __init__(self,limit=60):
        self.limit=limit;self.states=[]

    def record(self,before,after):
        if before==after:return False
        self.states.append(deepcopy(before))
        del self.states[:-self.limit]
        return True

    def pop(self):
        return self.states.pop() if self.states else None

    def clear(self):
        self.states.clear()


def undoable(function):
    @wraps(function)
    def wrapped(self,*args,**kwargs):
        with self._undo_transaction():
            return function(self,*args,**kwargs)
    return wrapped


class GeometryUndo:
    def _init_undo(self):
        self.undo_history=UndoHistory();self._undo_depth=0;self._undo_restoring=False

    @contextmanager
    def _undo_transaction(self):
        outer=not self._undo_depth and not self._undo_restoring
        before=self._capture_undo() if outer else None
        self._undo_depth+=1
        try:yield
        finally:
            self._undo_depth-=1
            if outer:
                self.undo_history.record(before,self._capture_undo())
                self._undo_changed()

    def _as_undoable(self,function):
        @wraps(function)
        def wrapped(*args,**kwargs):
            with self._undo_transaction():return function(*args,**kwargs)
        return wrapped

    def _undo_last(self):
        state=self.undo_history.pop()
        if state is None:return False
        self._undo_restoring=True
        try:self._restore_undo(state)
        finally:self._undo_restoring=False
        self._undo_changed()
        return True
