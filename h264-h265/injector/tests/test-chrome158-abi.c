#include "../src/trampoline_probe.c"
#include <assert.h>

void* _Znwm(size_t size) {
  void* result = calloc(1, size);
  assert(result);
  return result;
}

static uint64_t coded_size(void* self) {
  (void)self;
  return (UINT64_C(360) << 32) | 640;
}

static int initialize_calls;

static int initialize(void* self, const void* config, const void* delegate_config) {
  (void)self;
  assert(delegate_config);
  const uint8_t* bytes = config;
  for (size_t i = 0x38; i < 512; i++) {
    assert(bytes[i] == 0);
  }
  initialize_calls++;
  return 1;
}

static int create_calls;
static uint8_t create_status;

static void* create_wrapper(void* ret, int mode, int profile, int encryption,
                            void* callback) {
  (void)mode;
  (void)profile;
  (void)encryption;
  (void)callback;
  create_calls++;
  *(uint8_t*)ret = create_status;
  return ret;
}

int main(void) {
  g_chrome158_abi = 1;
  setenv("CHROME_HEVC_TRAMPOLINE_SPOOF_PROFILE", "1", 1);
  uint8_t* entries = calloc(4, SUPPORTED_PROFILE_SIZE);
  assert(entries);
  *(int*)entries = 1;
  entries[28] = 3;
  uintptr_t vector[3] = {(uintptr_t)entries, 1, 4};
  postprocess_supported_profiles(vector);
  assert(vector[0] == (uintptr_t)entries && vector[1] == 2 && vector[2] == 4);
  assert(*(int*)(entries + SUPPORTED_PROFILE_SIZE) == 16);
  assert(entries[SUPPORTED_PROFILE_SIZE + 28] == 3);
  postprocess_supported_profiles(vector);
  assert(vector[1] == 2);
  vector[1] = 5;
  postprocess_supported_profiles(vector);
  assert(vector[1] == 5);
  free(entries);

  void* vtable[64] = {0};
  vtable[4] = (void*)coded_size;
  vtable[62] = (void*)initialize;
  void** object = vtable;
  chrome158_svc_resolutions(vector, &object);
  assert(vector[1] == 1 && vector[2] == 1);
  assert(*(uint64_t*)vector[0] == coded_size(NULL));
  free((void*)vector[0]);

  uint32_t config[0x38 / 4] = {1, 640, 360};
  assert(chrome158_delegate_initialize(&object, config, config));
  assert(initialize_calls == 1);
  config[1] = 638;
  assert(!chrome158_delegate_initialize(&object, config, config));
  assert(initialize_calls == 1);

  setenv("CHROME_HEVC_TRAMPOLINE_REPLACE_H264_DELEGATE_WITH_H265", "1", 1);
  g_create_for_video_codec_trampoline = (void*)create_wrapper;
  uint8_t result = 1;
  for (int mode = 0; mode <= 4; mode++) {
    g_next_delegate_should_be_h265 = 0;
    create_for_video_codec_hook(&result, mode, 16, 0, NULL);
    assert(g_next_delegate_should_be_h265 == (mode >= 1 && mode <= 3));
  }
  create_status = 1;
  g_vaapi_create_trampoline = (void*)create_wrapper;
  setenv("CHROME_HEVC_TRAMPOLINE_RETRY_HEVC_CQP", "1", 1);
  for (int mode = 0; mode <= 4; mode++) {
    create_calls = 0;
    create_for_video_codec_hook(&result, mode, 16, 0, NULL);
    assert(create_calls == ((mode == 1 || mode == 3) ? 2 : 1));
    create_calls = 0;
    vaapi_create_hook(&result, mode, 17, 0, NULL);
    assert(create_calls == ((mode == 1 || mode == 3) ? 2 : 1));
  }
  puts("Chrome 158 ABI checks passed");
  return 0;
}
