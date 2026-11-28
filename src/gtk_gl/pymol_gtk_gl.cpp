// SPDX-License-Identifier: BSD-3-Clause
// Offscreen EGL OpenGL Compatibility Profile renderer for PyMOL-GTK.
// Allows PyMOL's OpenGL 2.1 Compatibility C++ renderer to run inside GTK4
// (Wayland, X11, and headless llvmpipe/Xvfb) via GdkMemoryTexture / DMA-BUF.

#define PY_SSIZE_T_CLEAN
#include <Python.h>

#include <epoxy/egl.h>
#include <epoxy/gl.h>

#include <cstring>
#include <vector>

namespace {

struct EGLCompatContext {
  PyObject_HEAD
  EGLDisplay display = EGL_NO_DISPLAY;
  EGLContext context = EGL_NO_CONTEXT;
  GLuint fbo = 0;
  GLuint color_rb = 0;
  GLuint depth_stencil_rb = 0;
  int width = 0;
  int height = 0;
  std::vector<unsigned char> read_buf;
};

void destroy_fbo(EGLCompatContext *self) {
  if (self->display != EGL_NO_DISPLAY && self->context != EGL_NO_CONTEXT) {
    eglMakeCurrent(self->display, EGL_NO_SURFACE, EGL_NO_SURFACE, self->context);
    if (self->depth_stencil_rb) {
      glDeleteRenderbuffers(1, &self->depth_stencil_rb);
      self->depth_stencil_rb = 0;
    }
    if (self->color_rb) {
      glDeleteRenderbuffers(1, &self->color_rb);
      self->color_rb = 0;
    }
    if (self->fbo) {
      glDeleteFramebuffers(1, &self->fbo);
      self->fbo = 0;
    }
  }
  self->width = 0;
  self->height = 0;
}

void EGLCompatContext_dealloc(EGLCompatContext *self) {
  destroy_fbo(self);
  if (self->display != EGL_NO_DISPLAY) {
    eglMakeCurrent(self->display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    if (self->context != EGL_NO_CONTEXT) {
      eglDestroyContext(self->display, self->context);
      self->context = EGL_NO_CONTEXT;
    }
    eglTerminate(self->display);
    self->display = EGL_NO_DISPLAY;
  }
  self->read_buf.clear();
  self->read_buf.shrink_to_fit();
  Py_TYPE(self)->tp_free(reinterpret_cast<PyObject *>(self));
}

int EGLCompatContext_init(EGLCompatContext *self, PyObject *args, PyObject *kwds) {
  (void)args;
  (void)kwds;

  // Obtain default EGL display (works across Mesa DRI, Wayland, X11, and llvmpipe)
  self->display = eglGetDisplay(EGL_DEFAULT_DISPLAY);
  if (self->display == EGL_NO_DISPLAY) {
    PyErr_SetString(PyExc_RuntimeError, "Failed to obtain EGL display");
    return -1;
  }

  EGLint major = 0, minor = 0;
  if (!eglInitialize(self->display, &major, &minor)) {
    PyErr_SetString(PyExc_RuntimeError, "eglInitialize failed");
    self->display = EGL_NO_DISPLAY;
    return -1;
  }

  if (!eglBindAPI(EGL_OPENGL_API)) {
    PyErr_SetString(PyExc_RuntimeError, "eglBindAPI(EGL_OPENGL_API) failed");
    return -1;
  }

  const EGLint config_attribs[] = {
      EGL_SURFACE_TYPE, EGL_PBUFFER_BIT,
      EGL_RENDERABLE_TYPE, EGL_OPENGL_BIT,
      EGL_RED_SIZE, 8,
      EGL_GREEN_SIZE, 8,
      EGL_BLUE_SIZE, 8,
      EGL_ALPHA_SIZE, 8,
      EGL_DEPTH_SIZE, 24,
      EGL_STENCIL_SIZE, 8,
      EGL_NONE,
  };
  EGLConfig config = nullptr;
  EGLint num_configs = 0;
  eglChooseConfig(self->display, config_attribs, &config, 1, &num_configs);

  // Request OpenGL 3.3 Compatibility Profile first, fallback to default compat
  const EGLint compat_attribs[] = {
      EGL_CONTEXT_MAJOR_VERSION, 3,
      EGL_CONTEXT_MINOR_VERSION, 3,
      EGL_CONTEXT_OPENGL_PROFILE_MASK, EGL_CONTEXT_OPENGL_COMPATIBILITY_PROFILE_BIT,
      EGL_NONE,
  };
  self->context = eglCreateContext(self->display, config, EGL_NO_CONTEXT, compat_attribs);
  if (self->context == EGL_NO_CONTEXT) {
    const EGLint fallback_attribs[] = {EGL_NONE};
    self->context = eglCreateContext(self->display, config, EGL_NO_CONTEXT, fallback_attribs);
  }
  if (self->context == EGL_NO_CONTEXT) {
    PyErr_SetString(PyExc_RuntimeError, "eglCreateContext (OpenGL Compat) failed");
    return -1;
  }

  if (!eglMakeCurrent(self->display, EGL_NO_SURFACE, EGL_NO_SURFACE, self->context)) {
    PyErr_SetString(PyExc_RuntimeError, "eglMakeCurrent (surfaceless) failed");
    return -1;
  }

  return 0;
}

PyObject *EGLCompatContext_make_current(EGLCompatContext *self, PyObject *Py_UNUSED(ignored)) {
  if (!eglMakeCurrent(self->display, EGL_NO_SURFACE, EGL_NO_SURFACE, self->context)) {
    PyErr_SetString(PyExc_RuntimeError, "eglMakeCurrent failed");
    return nullptr;
  }
  if (self->fbo != 0) {
    glBindFramebuffer(GL_FRAMEBUFFER, self->fbo);
    glDrawBuffer(GL_COLOR_ATTACHMENT0);
    glReadBuffer(GL_COLOR_ATTACHMENT0);
  }
  Py_RETURN_NONE;
}

PyObject *EGLCompatContext_done_current(EGLCompatContext *self, PyObject *Py_UNUSED(ignored)) {
  eglMakeCurrent(self->display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
  Py_RETURN_NONE;
}

PyObject *EGLCompatContext_resize(EGLCompatContext *self, PyObject *args) {
  int w = 0, h = 0;
  if (!PyArg_ParseTuple(args, "ii", &w, &h)) {
    return nullptr;
  }
  if (w < 1) w = 1;
  if (h < 1) h = 1;
  if (w == self->width && h == self->height && self->fbo != 0) {
    Py_RETURN_NONE;
  }

  if (!eglMakeCurrent(self->display, EGL_NO_SURFACE, EGL_NO_SURFACE, self->context)) {
    PyErr_SetString(PyExc_RuntimeError, "eglMakeCurrent failed in resize");
    return nullptr;
  }

  if (self->fbo == 0) {
    glGenFramebuffers(1, &self->fbo);
    glGenRenderbuffers(1, &self->color_rb);
    glGenRenderbuffers(1, &self->depth_stencil_rb);
  }

  glBindFramebuffer(GL_FRAMEBUFFER, self->fbo);

  glBindRenderbuffer(GL_RENDERBUFFER, self->color_rb);
  glRenderbufferStorage(GL_RENDERBUFFER, GL_RGBA8, w, h);
  glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_RENDERBUFFER, self->color_rb);

  glBindRenderbuffer(GL_RENDERBUFFER, self->depth_stencil_rb);
  glRenderbufferStorage(GL_RENDERBUFFER, GL_DEPTH24_STENCIL8, w, h);
  glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_DEPTH_STENCIL_ATTACHMENT, GL_RENDERBUFFER,
                            self->depth_stencil_rb);

  glBindRenderbuffer(GL_RENDERBUFFER, 0);

  GLenum status = glCheckFramebufferStatus(GL_FRAMEBUFFER);
  if (status != GL_FRAMEBUFFER_COMPLETE) {
    PyErr_Format(PyExc_RuntimeError, "Incomplete offscreen FBO status: 0x%x", status);
    return nullptr;
  }

  glDrawBuffer(GL_COLOR_ATTACHMENT0);
  glReadBuffer(GL_COLOR_ATTACHMENT0);
  glViewport(0, 0, w, h);

  self->width = w;
  self->height = h;
  self->read_buf.resize(static_cast<size_t>(w) * static_cast<size_t>(h) * 4U);
  Py_RETURN_NONE;
}

PyObject *EGLCompatContext_read_rgba_bytes(EGLCompatContext *self, PyObject *Py_UNUSED(ignored)) {
  if (self->fbo == 0 || self->width <= 0 || self->height <= 0) {
    return PyBytes_FromStringAndSize("", 0);
  }
  if (!eglMakeCurrent(self->display, EGL_NO_SURFACE, EGL_NO_SURFACE, self->context)) {
    PyErr_SetString(PyExc_RuntimeError, "eglMakeCurrent failed in read_rgba_bytes");
    return nullptr;
  }
  glBindFramebuffer(GL_READ_FRAMEBUFFER, self->fbo);
  glReadBuffer(GL_COLOR_ATTACHMENT0);
  glPixelStorei(GL_PACK_ALIGNMENT, 4);
  glReadPixels(0, 0, self->width, self->height, GL_RGBA, GL_UNSIGNED_BYTE,
               self->read_buf.data());
  return PyBytes_FromStringAndSize(reinterpret_cast<const char *>(self->read_buf.data()),
                                   static_cast<Py_ssize_t>(self->read_buf.size()));
}

PyObject *EGLCompatContext_get_fbo_id(EGLCompatContext *self, PyObject *Py_UNUSED(ignored)) {
  return PyLong_FromUnsignedLong(self->fbo);
}

PyMethodDef EGLCompatContext_methods[] = {
    {"make_current", reinterpret_cast<PyCFunction>(EGLCompatContext_make_current), METH_NOARGS,
     "Make the offscreen EGL Compatibility context and FBO current."},
    {"done_current", reinterpret_cast<PyCFunction>(EGLCompatContext_done_current), METH_NOARGS,
     "Release the current EGL context."},
    {"resize", reinterpret_cast<PyCFunction>(EGLCompatContext_resize), METH_VARARGS,
     "Resize the offscreen color/depth-stencil FBO."},
    {"read_rgba_bytes", reinterpret_cast<PyCFunction>(EGLCompatContext_read_rgba_bytes),
     METH_NOARGS, "Read back RGBA8 pixels from the offscreen FBO."},
    {"get_fbo_id", reinterpret_cast<PyCFunction>(EGLCompatContext_get_fbo_id), METH_NOARGS,
     "Return the offscreen OpenGL FBO handle."},
    {nullptr, nullptr, 0, nullptr},
};

PyTypeObject EGLCompatContextType = {
    PyVarObject_HEAD_INIT(nullptr, 0)
    "pymol._gtk_gl.EGLCompatContext",
    sizeof(EGLCompatContext),
};

PyModuleDef gtk_gl_module = {
    PyModuleDef_HEAD_INIT,
    "_gtk_gl",
    "Offscreen EGL Compatibility OpenGL bridge for PyMOL-GTK",
    -1,
    nullptr,
};

}  // namespace

PyMODINIT_FUNC PyInit__gtk_gl(void) {
  EGLCompatContextType.tp_dealloc =
      reinterpret_cast<destructor>(EGLCompatContext_dealloc);
  EGLCompatContextType.tp_flags = Py_TPFLAGS_DEFAULT;
  EGLCompatContextType.tp_doc =
      "Offscreen EGL OpenGL Compatibility Profile context";
  EGLCompatContextType.tp_methods = EGLCompatContext_methods;
  EGLCompatContextType.tp_init =
      reinterpret_cast<initproc>(EGLCompatContext_init);
  EGLCompatContextType.tp_new = PyType_GenericNew;

  if (PyType_Ready(&EGLCompatContextType) < 0) {
    return nullptr;
  }
  PyObject *m = PyModule_Create(&gtk_gl_module);
  if (!m) {
    return nullptr;
  }
  Py_INCREF(&EGLCompatContextType);
  if (PyModule_AddObject(m, "EGLCompatContext",
                         reinterpret_cast<PyObject *>(&EGLCompatContextType)) < 0) {
    Py_DECREF(&EGLCompatContextType);
    Py_DECREF(m);
    return nullptr;
  }
  return m;
}
