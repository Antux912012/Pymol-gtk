// SPDX-License-Identifier: BSD-3-Clause
// Offscreen EGL OpenGL Compatibility Profile renderer for SilMOriL.
// Based on PyMOL(TM) technology. PyMOL is a trademark of Schrodinger, LLC.

#define PY_SSIZE_T_CLEAN
#include <Python.h>

#include <epoxy/egl.h>
#include <epoxy/gl.h>

#include <algorithm>
#include <cstdint>
#include <cstring>
#include <unistd.h>

#ifndef EGL_PLATFORM_SURFACELESS_MESA
#define EGL_PLATFORM_SURFACELESS_MESA 0x31DD
#endif
#ifndef EGL_PLATFORM_DEVICE_EXT
#define EGL_PLATFORM_DEVICE_EXT 0x313F
#endif

namespace {

constexpr int kMaxConsecutiveDmabufFailures = 3;

EGLDisplay acquire_egl_display() {
  auto try_display = [](EGLDisplay dpy) -> EGLDisplay {
    if (dpy == EGL_NO_DISPLAY) {
      return EGL_NO_DISPLAY;
    }
    EGLint major = 0, minor = 0;
    if (eglInitialize(dpy, &major, &minor)) {
      return dpy;
    }
    return EGL_NO_DISPLAY;
  };

  auto get_platform_dpy = [](EGLenum platform, void *native_display) -> EGLDisplay {
    if (epoxy_has_egl_extension(EGL_NO_DISPLAY, "EGL_EXT_platform_base")) {
      return eglGetPlatformDisplayEXT(platform, native_display, nullptr);
    }
    if (epoxy_egl_version(EGL_NO_DISPLAY) >= 15) {
      return eglGetPlatformDisplay(platform, native_display, nullptr);
    }
    return EGL_NO_DISPLAY;
  };

  if (epoxy_has_egl_extension(EGL_NO_DISPLAY, "EGL_MESA_platform_surfaceless")) {
    EGLDisplay dpy = try_display(get_platform_dpy(EGL_PLATFORM_SURFACELESS_MESA, EGL_DEFAULT_DISPLAY));
    if (dpy != EGL_NO_DISPLAY) {
      return dpy;
    }
  }

  if (EGLDisplay dpy = try_display(eglGetDisplay(EGL_DEFAULT_DISPLAY)); dpy != EGL_NO_DISPLAY) {
    return dpy;
  }

  if (epoxy_has_egl_extension(EGL_NO_DISPLAY, "EGL_EXT_device_enumeration") &&
      epoxy_has_egl_extension(EGL_NO_DISPLAY, "EGL_EXT_platform_device")) {
    EGLDeviceEXT devices[8] = {};
    EGLint num_devices = 0;
    if (eglQueryDevicesEXT(8, devices, &num_devices)) {
      for (EGLint i = 0; i < num_devices; ++i) {
        EGLDisplay dpy = try_display(get_platform_dpy(EGL_PLATFORM_DEVICE_EXT, devices[i]));
        if (dpy != EGL_NO_DISPLAY) {
          return dpy;
        }
      }
    }
  }

  return EGL_NO_DISPLAY;
}

void drain_gl_errors() {
  for (int i = 0; i < 64 && glGetError() != GL_NO_ERROR; ++i) {
  }
}

struct EGLCompatContext {
  PyObject_HEAD
  EGLDisplay display = EGL_NO_DISPLAY;
  EGLContext context = EGL_NO_CONTEXT;
  GLuint fbo = 0;
  GLuint color_tex = 0;
  GLuint depth_stencil_rb = 0;
  EGLImageKHR egl_image = EGL_NO_IMAGE_KHR;
  bool dmabuf_supported = false;
  bool fence_sync_supported = false;
  int dmabuf_failures = 0;
  int max_fbo_dim = 8192;
  int width = 0;
  int height = 0;
};

void destroy_fbo(EGLCompatContext *self) {
  if (self->display != EGL_NO_DISPLAY && self->context != EGL_NO_CONTEXT) {
    EGLBoolean made_current = EGL_TRUE;
    if (eglGetCurrentContext() != self->context) {
      made_current = eglMakeCurrent(self->display, EGL_NO_SURFACE, EGL_NO_SURFACE, self->context);
    }
    if (made_current) {
      if (self->egl_image != EGL_NO_IMAGE_KHR) {
        eglDestroyImageKHR(self->display, self->egl_image);
        self->egl_image = EGL_NO_IMAGE_KHR;
      }
      if (self->depth_stencil_rb) {
        glDeleteRenderbuffers(1, &self->depth_stencil_rb);
        self->depth_stencil_rb = 0;
      }
      if (self->color_tex) {
        glDeleteTextures(1, &self->color_tex);
        self->color_tex = 0;
      }
      if (self->fbo) {
        glDeleteFramebuffers(1, &self->fbo);
        self->fbo = 0;
      }
    }
  }
  self->width = 0;
  self->height = 0;
}

void destroy_context_resources(EGLCompatContext *self) {
  destroy_fbo(self);
  if (self->display != EGL_NO_DISPLAY && self->context != EGL_NO_CONTEXT) {
    if (eglGetCurrentContext() == self->context) {
      eglMakeCurrent(self->display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    }
    eglDestroyContext(self->display, self->context);
    self->context = EGL_NO_CONTEXT;
  }
  // Never call eglTerminate() on a potentially shared process EGLDisplay.
  self->display = EGL_NO_DISPLAY;
}

void EGLCompatContext_dealloc(EGLCompatContext *self) {
  destroy_context_resources(self);
  Py_TYPE(self)->tp_free(reinterpret_cast<PyObject *>(self));
}

PyObject *EGLCompatContext_destroy(EGLCompatContext *self, PyObject *Py_UNUSED(ignored)) {
  destroy_context_resources(self);
  Py_RETURN_NONE;
}

int EGLCompatContext_init(EGLCompatContext *self, PyObject *args, PyObject *kwds) {
  (void)args;
  (void)kwds;

  self->display = acquire_egl_display();
  if (self->display == EGL_NO_DISPLAY) {
    PyErr_SetString(PyExc_RuntimeError, "Failed to initialize an EGL display");
    return -1;
  }

  if (!eglBindAPI(EGL_OPENGL_API)) {
    PyErr_SetString(PyExc_RuntimeError, "eglBindAPI(EGL_OPENGL_API) failed");
    return -1;
  }

  const EGLint config_attribs[] = {
      EGL_SURFACE_TYPE, EGL_DONT_CARE,
      EGL_RENDERABLE_TYPE, EGL_OPENGL_BIT,
      EGL_RED_SIZE, 8,
      EGL_GREEN_SIZE, 8,
      EGL_BLUE_SIZE, 8,
      EGL_ALPHA_SIZE, 8,
      EGL_DEPTH_SIZE, 24,
      EGL_STENCIL_SIZE, 8,
      EGL_NONE,
  };
  const EGLint fallback_config_attribs[] = {
      EGL_SURFACE_TYPE, EGL_DONT_CARE,
      EGL_RENDERABLE_TYPE, EGL_OPENGL_BIT,
      EGL_RED_SIZE, 8,
      EGL_GREEN_SIZE, 8,
      EGL_BLUE_SIZE, 8,
      EGL_ALPHA_SIZE, 8,
      EGL_NONE,
  };
  const EGLint minimal_config_attribs[] = {
      EGL_SURFACE_TYPE, EGL_DONT_CARE,
      EGL_RENDERABLE_TYPE, EGL_OPENGL_BIT,
      EGL_NONE,
  };
  EGLConfig config = nullptr;
  EGLint num_configs = 0;
  if ((!eglChooseConfig(self->display, config_attribs, &config, 1, &num_configs) ||
       num_configs < 1 || config == nullptr) &&
      (!eglChooseConfig(self->display, fallback_config_attribs, &config, 1, &num_configs) ||
       num_configs < 1 || config == nullptr) &&
      (!eglChooseConfig(self->display, minimal_config_attribs, &config, 1, &num_configs) ||
       num_configs < 1 || config == nullptr)) {
    if (!epoxy_has_egl_extension(self->display, "EGL_KHR_no_config_context")) {
      PyErr_SetString(PyExc_RuntimeError, "eglChooseConfig failed");
      return -1;
    }
    config = EGL_NO_CONFIG_KHR;
  }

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

  GLint max_tex = 8192;
  GLint max_rb = 8192;
  GLint max_vp[2] = {8192, 8192};
  glGetIntegerv(GL_MAX_TEXTURE_SIZE, &max_tex);
  glGetIntegerv(GL_MAX_RENDERBUFFER_SIZE, &max_rb);
  glGetIntegerv(GL_MAX_VIEWPORT_DIMS, max_vp);
  int limit = std::min({max_tex, max_rb, max_vp[0], max_vp[1], 16384});
  self->max_fbo_dim = std::max(1, limit);

  self->dmabuf_supported =
      epoxy_has_egl_extension(self->display, "EGL_KHR_image_base") &&
      epoxy_has_egl_extension(self->display, "EGL_KHR_gl_texture_2D_image") &&
      epoxy_has_egl_extension(self->display, "EGL_MESA_image_dma_buf_export");
  self->fence_sync_supported =
      epoxy_has_egl_extension(self->display, "EGL_KHR_fence_sync");
  self->dmabuf_failures = 0;

  return 0;
}

PyObject *EGLCompatContext_make_current(EGLCompatContext *self, PyObject *Py_UNUSED(ignored)) {
  if (self->display == EGL_NO_DISPLAY || self->context == EGL_NO_CONTEXT) {
    PyErr_SetString(PyExc_RuntimeError, "EGL context is not initialized");
    return nullptr;
  }
  if (eglGetCurrentContext() != self->context) {
    if (!eglMakeCurrent(self->display, EGL_NO_SURFACE, EGL_NO_SURFACE, self->context)) {
      PyErr_SetString(PyExc_RuntimeError, "eglMakeCurrent failed");
      return nullptr;
    }
  }
  if (self->fbo != 0) {
    glBindFramebuffer(GL_FRAMEBUFFER, self->fbo);
    glDrawBuffer(GL_COLOR_ATTACHMENT0);
    glReadBuffer(GL_COLOR_ATTACHMENT0);
  }
  Py_RETURN_NONE;
}

PyObject *EGLCompatContext_done_current(EGLCompatContext *self, PyObject *Py_UNUSED(ignored)) {
  if (self->display != EGL_NO_DISPLAY && eglGetCurrentContext() == self->context) {
    eglMakeCurrent(self->display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
  }
  Py_RETURN_NONE;
}

PyObject *EGLCompatContext_resize(EGLCompatContext *self, PyObject *args) {
  if (self->display == EGL_NO_DISPLAY || self->context == EGL_NO_CONTEXT) {
    PyErr_SetString(PyExc_RuntimeError, "EGL context is not initialized");
    return nullptr;
  }
  int w = 0, h = 0;
  if (!PyArg_ParseTuple(args, "ii", &w, &h)) {
    return nullptr;
  }
  w = std::clamp(w, 1, self->max_fbo_dim);
  h = std::clamp(h, 1, self->max_fbo_dim);
  if (w == self->width && h == self->height && self->fbo != 0) {
    return Py_BuildValue("(ii)", self->width, self->height);
  }

  if (eglGetCurrentContext() != self->context) {
    if (!eglMakeCurrent(self->display, EGL_NO_SURFACE, EGL_NO_SURFACE, self->context)) {
      PyErr_SetString(PyExc_RuntimeError, "eglMakeCurrent failed in resize");
      return nullptr;
    }
  }

  if (self->egl_image != EGL_NO_IMAGE_KHR) {
    eglDestroyImageKHR(self->display, self->egl_image);
    self->egl_image = EGL_NO_IMAGE_KHR;
  }

  if (self->fbo == 0) {
    glGenFramebuffers(1, &self->fbo);
    glGenTextures(1, &self->color_tex);
    glGenRenderbuffers(1, &self->depth_stencil_rb);
  }

  drain_gl_errors();

  GLint prev_tex = 0;
  glGetIntegerv(GL_TEXTURE_BINDING_2D, &prev_tex);
  glBindTexture(GL_TEXTURE_2D, self->color_tex);
  glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
  glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
  glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
  glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
  glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, w, h, 0, GL_RGBA, GL_UNSIGNED_BYTE, nullptr);
  glBindTexture(GL_TEXTURE_2D, static_cast<GLuint>(prev_tex));

  GLenum tex_err = glGetError();
  if (tex_err != GL_NO_ERROR) {
    PyErr_Format(PyExc_RuntimeError, "FBO color texture allocation failed: GL error 0x%x", tex_err);
    return nullptr;
  }

  glBindFramebuffer(GL_FRAMEBUFFER, self->fbo);
  glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, self->color_tex, 0);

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
  return Py_BuildValue("(ii)", self->width, self->height);
}

PyObject *read_pixels_to_pybytes(EGLCompatContext *self, GLenum format) {
  if (self->display == EGL_NO_DISPLAY || self->context == EGL_NO_CONTEXT ||
      self->fbo == 0 || self->width <= 0 || self->height <= 0) {
    return PyBytes_FromStringAndSize("", 0);
  }
  if (self->width > (PY_SSIZE_T_MAX / 4) / self->height) {
    PyErr_SetString(PyExc_OverflowError, "Framebuffer size exceeds Py_ssize_t");
    return nullptr;
  }
  if (eglGetCurrentContext() != self->context) {
    if (!eglMakeCurrent(self->display, EGL_NO_SURFACE, EGL_NO_SURFACE, self->context)) {
      PyErr_SetString(PyExc_RuntimeError, "eglMakeCurrent failed in read_pixels");
      return nullptr;
    }
  }
  const Py_ssize_t byte_size =
      static_cast<Py_ssize_t>(self->width) * static_cast<Py_ssize_t>(self->height) * 4;
  PyObject *bytes_obj = PyBytes_FromStringAndSize(nullptr, byte_size);
  if (!bytes_obj) {
    return nullptr;
  }

  GLint prev_read_fbo = 0;
  GLint prev_align = 4;
  GLint prev_row_len = 0;
  glGetIntegerv(GL_READ_FRAMEBUFFER_BINDING, &prev_read_fbo);
  glGetIntegerv(GL_PACK_ALIGNMENT, &prev_align);
  glGetIntegerv(GL_PACK_ROW_LENGTH, &prev_row_len);

  drain_gl_errors();

  glBindFramebuffer(GL_READ_FRAMEBUFFER, self->fbo);
  glReadBuffer(GL_COLOR_ATTACHMENT0);
  glPixelStorei(GL_PACK_ALIGNMENT, 4);
  glPixelStorei(GL_PACK_ROW_LENGTH, 0);
  glReadPixels(0, 0, self->width, self->height, format, GL_UNSIGNED_BYTE,
               PyBytes_AS_STRING(bytes_obj));
  GLenum err = glGetError();

  glPixelStorei(GL_PACK_ROW_LENGTH, prev_row_len);
  glPixelStorei(GL_PACK_ALIGNMENT, prev_align);
  glBindFramebuffer(GL_READ_FRAMEBUFFER, static_cast<GLuint>(prev_read_fbo));

  if (err != GL_NO_ERROR) {
    Py_DECREF(bytes_obj);
    PyErr_Format(PyExc_RuntimeError, "glReadPixels failed with GL error 0x%x", err);
    return nullptr;
  }
  return bytes_obj;
}

PyObject *EGLCompatContext_read_rgba_bytes(EGLCompatContext *self, PyObject *Py_UNUSED(ignored)) {
  return read_pixels_to_pybytes(self, GL_RGBA);
}

PyObject *EGLCompatContext_read_bgra_bytes(EGLCompatContext *self, PyObject *Py_UNUSED(ignored)) {
  return read_pixels_to_pybytes(self, GL_BGRA);
}

PyObject *EGLCompatContext_export_dmabuf(EGLCompatContext *self, PyObject *Py_UNUSED(ignored)) {
  if (!self->dmabuf_supported || self->dmabuf_failures >= kMaxConsecutiveDmabufFailures ||
      self->fbo == 0 || self->color_tex == 0 || self->width <= 0 || self->height <= 0) {
    Py_RETURN_NONE;
  }
  if (eglGetCurrentContext() != self->context) {
    if (!eglMakeCurrent(self->display, EGL_NO_SURFACE, EGL_NO_SURFACE, self->context)) {
      Py_RETURN_NONE;
    }
  }

  if (self->fence_sync_supported) {
    glFlush();
    EGLSyncKHR sync = eglCreateSyncKHR(self->display, EGL_SYNC_FENCE_KHR, nullptr);
    if (sync != EGL_NO_SYNC_KHR) {
      eglClientWaitSyncKHR(self->display, sync, EGL_SYNC_FLUSH_COMMANDS_BIT_KHR,
                           500000000ULL);
      eglDestroySyncKHR(self->display, sync);
    } else {
      glFinish();
    }
  } else {
    glFinish();
  }

  if (self->egl_image == EGL_NO_IMAGE_KHR) {
    self->egl_image = eglCreateImageKHR(
        self->display, self->context, EGL_GL_TEXTURE_2D_KHR,
        reinterpret_cast<EGLClientBuffer>(static_cast<uintptr_t>(self->color_tex)),
        nullptr);
    if (self->egl_image == EGL_NO_IMAGE_KHR) {
      self->dmabuf_failures += 1;
      Py_RETURN_NONE;
    }
  }

  int fourcc = 0;
  int num_planes = 0;
  EGLuint64KHR modifier = 0;
  if (!eglExportDMABUFImageQueryMESA(self->display, self->egl_image,
                                     &fourcc, &num_planes, &modifier) ||
      num_planes < 1 || num_planes > 4) {
    self->dmabuf_failures += 1;
    Py_RETURN_NONE;
  }

  int fds[4] = {-1, -1, -1, -1};
  EGLint strides[4] = {0, 0, 0, 0};
  EGLint offsets[4] = {0, 0, 0, 0};
  if (!eglExportDMABUFImageMESA(self->display, self->egl_image, fds, strides, offsets)) {
    for (int i = 0; i < num_planes; ++i) {
      if (fds[i] >= 0) close(fds[i]);
    }
    self->dmabuf_failures += 1;
    Py_RETURN_NONE;
  }

  self->dmabuf_failures = 0;

  PyObject *py_fds = PyList_New(num_planes);
  PyObject *py_strides = PyList_New(num_planes);
  PyObject *py_offsets = PyList_New(num_planes);
  if (!py_fds || !py_strides || !py_offsets) {
    Py_XDECREF(py_fds);
    Py_XDECREF(py_strides);
    Py_XDECREF(py_offsets);
    for (int i = 0; i < num_planes; ++i) {
      if (fds[i] >= 0) close(fds[i]);
    }
    return nullptr;
  }
  for (int i = 0; i < num_planes; ++i) {
    PyObject *pfd = PyLong_FromLong(fds[i]);
    PyObject *pstr = PyLong_FromLong(strides[i]);
    PyObject *poff = PyLong_FromLong(offsets[i]);
    if (!pfd || !pstr || !poff) {
      Py_XDECREF(pfd);
      Py_XDECREF(pstr);
      Py_XDECREF(poff);
      Py_DECREF(py_fds);
      Py_DECREF(py_strides);
      Py_DECREF(py_offsets);
      for (int j = i; j < num_planes; ++j) {
        if (fds[j] >= 0) close(fds[j]);
      }
      return nullptr;
    }
    PyList_SET_ITEM(py_fds, i, pfd);
    PyList_SET_ITEM(py_strides, i, pstr);
    PyList_SET_ITEM(py_offsets, i, poff);
  }

  PyObject *res = Py_BuildValue("(NiiKNNi)", py_fds, self->width, self->height,
                                static_cast<unsigned long long>(modifier),
                                py_strides, py_offsets, fourcc);
  if (!res) {
    for (int i = 0; i < num_planes; ++i) {
      if (fds[i] >= 0) close(fds[i]);
    }
    return nullptr;
  }
  return res;
}

PyObject *EGLCompatContext_get_fbo_id(EGLCompatContext *self, PyObject *Py_UNUSED(ignored)) {
  return PyLong_FromUnsignedLong(self->fbo);
}

PyMethodDef EGLCompatContext_methods[] = {
    {"make_current", reinterpret_cast<PyCFunction>(EGLCompatContext_make_current), METH_NOARGS,
     "Make the offscreen EGL Compatibility context and FBO current."},
    {"done_current", reinterpret_cast<PyCFunction>(EGLCompatContext_done_current), METH_NOARGS,
     "Release the current EGL context if owned by this instance."},
    {"resize", reinterpret_cast<PyCFunction>(EGLCompatContext_resize), METH_VARARGS,
     "Resize the offscreen FBO clamped to GPU limits and return (width, height)."},
    {"read_rgba_bytes", reinterpret_cast<PyCFunction>(EGLCompatContext_read_rgba_bytes),
     METH_NOARGS, "Read back RGBA8 pixels from the offscreen FBO."},
    {"read_bgra_bytes", reinterpret_cast<PyCFunction>(EGLCompatContext_read_bgra_bytes),
     METH_NOARGS, "Read back native BGRA8 pixels from the offscreen FBO."},
    {"export_dmabuf", reinterpret_cast<PyCFunction>(EGLCompatContext_export_dmabuf),
     METH_NOARGS, "Export the offscreen color texture as a DMA-BUF tuple or None."},
    {"get_fbo_id", reinterpret_cast<PyCFunction>(EGLCompatContext_get_fbo_id), METH_NOARGS,
     "Return the offscreen OpenGL FBO handle."},
    {"destroy", reinterpret_cast<PyCFunction>(EGLCompatContext_destroy), METH_NOARGS,
     "Deterministically release per-context FBO and EGLContext resources."},
    {nullptr, nullptr, 0, nullptr},
};

PyTypeObject EGLCompatContextType{};
PyModuleDef gtk_gl_module{};

}  // namespace

PyMODINIT_FUNC PyInit__gtk_gl(void) {
  std::memset(&EGLCompatContextType, 0, sizeof(EGLCompatContextType));
  Py_SET_REFCNT(reinterpret_cast<PyObject *>(&EGLCompatContextType), 1);
  EGLCompatContextType.tp_name = "pymol._gtk_gl.EGLCompatContext";
  EGLCompatContextType.tp_basicsize = sizeof(EGLCompatContext);
  EGLCompatContextType.tp_dealloc =
      reinterpret_cast<destructor>(EGLCompatContext_dealloc);
  EGLCompatContextType.tp_flags = Py_TPFLAGS_DEFAULT;
  EGLCompatContextType.tp_doc =
      "Offscreen EGL OpenGL Compatibility Profile context for SilMOriL";
  EGLCompatContextType.tp_methods = EGLCompatContext_methods;
  EGLCompatContextType.tp_init =
      reinterpret_cast<initproc>(EGLCompatContext_init);
  EGLCompatContextType.tp_new = PyType_GenericNew;

  if (PyType_Ready(&EGLCompatContextType) < 0) {
    return nullptr;
  }

  std::memset(&gtk_gl_module, 0, sizeof(gtk_gl_module));
  Py_SET_REFCNT(reinterpret_cast<PyObject *>(&gtk_gl_module), 1);
  gtk_gl_module.m_name = "_gtk_gl";
  gtk_gl_module.m_doc = "Offscreen EGL Compatibility OpenGL bridge for SilMOriL";
  gtk_gl_module.m_size = -1;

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
