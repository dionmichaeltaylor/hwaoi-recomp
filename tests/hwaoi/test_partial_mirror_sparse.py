"""Partial VRAM mirror: the Vulkan sequence vk_memory.c uses, run on a Vulkan device with sparse buffer residency.

A sparse buffer with the pool usage, 2 MiB regions bound with vkQueueBindSparse signalling a binary semaphore that the
next vkQueueSubmit2 waits for (no CPU wait; some regions before the first copy, one later), whole-region and page copies from a host buffer at the same offsets, then the resident bytes read
back with a copy and compared with the host buffer. Runs under the Khronos validation layer when it is installed; a validation
error fails the test. Skipped without a C compiler, the Vulkan headers and loader, or a device with sparseBinding and
sparseResidencyBuffer (Mesa's lavapipe has both). This checks the API use, not vk_memory.c itself.
"""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

SRC = r'''
#include <vulkan/vulkan.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define R (2u << 20)
#define CHECK(x) do { VkResult r_ = (x); if (r_ != VK_SUCCESS) { printf("fail %s = %d\n", #x, r_); return 1; } } while (0)
static int errors;
static VKAPI_ATTR VkBool32 VKAPI_CALL msg(VkDebugUtilsMessageSeverityFlagBitsEXT s, VkDebugUtilsMessageTypeFlagsEXT t,
                                        const VkDebugUtilsMessengerCallbackDataEXT *d, void *u) {
    (void)t, (void)u;
    if (s & VK_DEBUG_UTILS_MESSAGE_SEVERITY_ERROR_BIT_EXT) { errors++; printf("validation: %s\n", d->pMessage); }
    return VK_FALSE;
}
static uint32_t pick_type(const VkPhysicalDeviceMemoryProperties *mp, uint32_t bits, VkMemoryPropertyFlags want) {
    for (uint32_t i = 0; i < mp->memoryTypeCount; i++)
        if ((bits & (1u << i)) && (mp->memoryTypes[i].propertyFlags & want) == want) return i;
    return UINT32_MAX;
}
int main(int argc, char **argv) {
    int validate = argc > 1 && !strcmp(argv[1], "validate");
    const char *layer = "VK_LAYER_KHRONOS_validation", *ext = VK_EXT_DEBUG_UTILS_EXTENSION_NAME;
    VkApplicationInfo app = {.sType = VK_STRUCTURE_TYPE_APPLICATION_INFO, .apiVersion = VK_API_VERSION_1_3};
    VkInstanceCreateInfo ii = {.sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO, .pApplicationInfo = &app,
                               .enabledLayerCount = validate, .ppEnabledLayerNames = &layer,
                               .enabledExtensionCount = validate, .ppEnabledExtensionNames = &ext};
    VkInstance inst;
    if (vkCreateInstance(&ii, NULL, &inst) != VK_SUCCESS) { puts("skip: no instance"); return 0; }
    VkDebugUtilsMessengerEXT dm = VK_NULL_HANDLE;
    if (validate) {
        VkDebugUtilsMessengerCreateInfoEXT di = {.sType = VK_STRUCTURE_TYPE_DEBUG_UTILS_MESSENGER_CREATE_INFO_EXT,
            .messageSeverity = VK_DEBUG_UTILS_MESSAGE_SEVERITY_ERROR_BIT_EXT | VK_DEBUG_UTILS_MESSAGE_SEVERITY_WARNING_BIT_EXT,
            .messageType = VK_DEBUG_UTILS_MESSAGE_TYPE_VALIDATION_BIT_EXT | VK_DEBUG_UTILS_MESSAGE_TYPE_GENERAL_BIT_EXT,
            .pfnUserCallback = msg};
        PFN_vkCreateDebugUtilsMessengerEXT f = (PFN_vkCreateDebugUtilsMessengerEXT)vkGetInstanceProcAddr(inst, "vkCreateDebugUtilsMessengerEXT");
        CHECK(f(inst, &di, NULL, &dm));
    }
    uint32_t n = 1;
    VkPhysicalDevice pd;
    vkEnumeratePhysicalDevices(inst, &n, &pd);
    if (!n) { puts("skip: no device"); return 0; }
    VkPhysicalDeviceFeatures feat;
    vkGetPhysicalDeviceFeatures(pd, &feat);
    uint32_t nq = 0;
    vkGetPhysicalDeviceQueueFamilyProperties(pd, &nq, NULL);
    VkQueueFamilyProperties qp[16];
    if (nq > 16) nq = 16;
    vkGetPhysicalDeviceQueueFamilyProperties(pd, &nq, qp);
    uint32_t fam = UINT32_MAX;
    for (uint32_t i = 0; i < nq; i++)
        if ((qp[i].queueFlags & VK_QUEUE_GRAPHICS_BIT) && (qp[i].queueFlags & VK_QUEUE_SPARSE_BINDING_BIT)) { fam = i; break; }
    if (!feat.sparseBinding || !feat.sparseResidencyBuffer || fam == UINT32_MAX) { puts("skip: no sparse residency"); return 0; }
    float prio = 1;
    VkDeviceQueueCreateInfo qi = {.sType = VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO, .queueFamilyIndex = fam,
                                  .queueCount = 1, .pQueuePriorities = &prio};
    VkPhysicalDeviceFeatures en = {.sparseBinding = 1, .sparseResidencyBuffer = 1};
    VkPhysicalDeviceVulkan13Features f13 = {.sType = VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_3_FEATURES,
                                            .synchronization2 = 1};   // the runtime enables it too
    VkDeviceCreateInfo dci = {.sType = VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO, .pNext = &f13, .queueCreateInfoCount = 1,
                              .pQueueCreateInfos = &qi, .pEnabledFeatures = &en};
    VkDevice dev;
    CHECK(vkCreateDevice(pd, &dci, NULL, &dev));
    VkQueue q;
    vkGetDeviceQueue(dev, fam, 0, &q);
    VkPhysicalDeviceMemoryProperties mp;
    vkGetPhysicalDeviceMemoryProperties(pd, &mp);

    const uint32_t regions = 6;                 // a 12 MiB "pool"; its last region is partial (pool ends 1 MiB early)
    const VkDeviceSize pool = regions * (VkDeviceSize)R - (1u << 20);
    VkBufferUsageFlags usage = VK_BUFFER_USAGE_TRANSFER_SRC_BIT | VK_BUFFER_USAGE_TRANSFER_DST_BIT |
        VK_BUFFER_USAGE_UNIFORM_TEXEL_BUFFER_BIT | VK_BUFFER_USAGE_STORAGE_TEXEL_BUFFER_BIT |
        VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT | VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_INDEX_BUFFER_BIT |
        VK_BUFFER_USAGE_VERTEX_BUFFER_BIT | VK_BUFFER_USAGE_INDIRECT_BUFFER_BIT;
    VkBufferCreateInfo sbi = {.sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,
                              .flags = VK_BUFFER_CREATE_SPARSE_BINDING_BIT | VK_BUFFER_CREATE_SPARSE_RESIDENCY_BIT,
                              .size = regions * (VkDeviceSize)R, .usage = usage, .sharingMode = VK_SHARING_MODE_EXCLUSIVE};
    VkBuffer sparse;
    CHECK(vkCreateBuffer(dev, &sbi, NULL, &sparse));
    VkMemoryRequirements req;
    vkGetBufferMemoryRequirements(dev, sparse, &req);
    if (!req.alignment || R % req.alignment) { printf("fail: alignment %llu\n", (unsigned long long)req.alignment); return 1; }
    uint32_t dtype = pick_type(&mp, req.memoryTypeBits, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT);
    if (dtype == UINT32_MAX) dtype = pick_type(&mp, req.memoryTypeBits, 0);

    // The host "pool" with a pattern, and a readback buffer.
    VkBufferCreateInfo hbi = {.sType = VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO, .size = pool, .usage = usage,
                              .sharingMode = VK_SHARING_MODE_EXCLUSIVE};
    VkBuffer host, back;
    CHECK(vkCreateBuffer(dev, &hbi, NULL, &host));
    CHECK(vkCreateBuffer(dev, &hbi, NULL, &back));
    VkDeviceMemory hm, bm;
    VkBuffer hb[2] = {host, back};
    VkDeviceMemory *mm[2] = {&hm, &bm};
    void *map[2];
    for (int i = 0; i < 2; i++) {
        VkMemoryRequirements hr;
        vkGetBufferMemoryRequirements(dev, hb[i], &hr);
        VkMemoryAllocateInfo ai = {.sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, .allocationSize = hr.size,
            .memoryTypeIndex = pick_type(&mp, hr.memoryTypeBits, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT)};
        CHECK(vkAllocateMemory(dev, &ai, NULL, mm[i]));
        CHECK(vkBindBufferMemory(dev, hb[i], *mm[i], 0));
        CHECK(vkMapMemory(dev, *mm[i], 0, VK_WHOLE_SIZE, 0, &map[i]));
    }
    uint32_t *h = map[0];
    for (VkDeviceSize i = 0; i < pool / 4; i++) h[i] = (uint32_t)(i * 2654435761u);

    VkFenceCreateInfo fi = {.sType = VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
    VkFence fence;
    CHECK(vkCreateFence(dev, &fi, NULL, &fence));
    VkSemaphoreCreateInfo semi = {.sType = VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO};
    VkSemaphore bound;
    CHECK(vkCreateSemaphore(dev, &semi, NULL, &bound));
    VkCommandPoolCreateInfo pci = {.sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,
                                   .flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT, .queueFamilyIndex = fam};
    VkCommandPool cp;
    CHECK(vkCreateCommandPool(dev, &pci, NULL, &cp));
    VkCommandBufferAllocateInfo cai = {.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, .commandPool = cp,
                                       .level = VK_COMMAND_BUFFER_LEVEL_PRIMARY, .commandBufferCount = 1};
    VkCommandBuffer cb;
    CHECK(vkAllocateCommandBuffers(dev, &cai, &cb));
    VkDeviceMemory region_mem[6] = {0};
    int resident[6] = {0};

    for (int round = 0; round < 2; round++) {
        // Round 0 binds regions 1, 2 and 5 (the partial last one); round 1 adds region 3, as a later promotion.
        uint32_t want[3], nw = 0;
        if (!round) want[nw++] = 1, want[nw++] = 2, want[nw++] = 5;
        else want[nw++] = 3;
        VkSparseMemoryBind binds[3];
        for (uint32_t k = 0; k < nw; k++) {
            VkMemoryAllocateInfo ai = {.sType = VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, .allocationSize = R, .memoryTypeIndex = dtype};
            CHECK(vkAllocateMemory(dev, &ai, NULL, &region_mem[want[k]]));
            binds[k] = (VkSparseMemoryBind){.resourceOffset = (VkDeviceSize)want[k] * R, .size = R,
                                            .memory = region_mem[want[k]], .memoryOffset = 0};
            resident[want[k]] = 1;
        }
        VkSparseBufferMemoryBindInfo bb = {.buffer = sparse, .bindCount = nw, .pBinds = binds};
        VkBindSparseInfo bs = {.sType = VK_STRUCTURE_TYPE_BIND_SPARSE_INFO, .bufferBindCount = 1, .pBufferBinds = &bb,
                               .signalSemaphoreCount = 1, .pSignalSemaphores = &bound};
        CHECK(vkQueueBindSparse(q, 1, &bs, VK_NULL_HANDLE));
        if (round) for (VkDeviceSize i = (3u * R / 2) / 4; i < (3u * R / 2) / 4 + 1024; i++) h[i] ^= 0xa5a5a5a5u;   // a CPU write: one page of region 1

        // Prologue: whole copies of the new regions (clipped to the pool), plus a page of region 1 in round 1.
        VkCommandBufferBeginInfo bi = {.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
        CHECK(vkBeginCommandBuffer(cb, &bi));
        VkBufferCopy cps[4];
        uint32_t nc = 0;
        for (uint32_t k = 0; k < nw; k++) {
            VkDeviceSize off = (VkDeviceSize)want[k] * R, len = off + R > pool ? pool - off : R;
            cps[nc++] = (VkBufferCopy){off, off, len};
        }
        if (round) cps[nc++] = (VkBufferCopy){3u * R / 2, 3u * R / 2, 4096};   // the written page of region 1 (3 MiB)
        vkCmdCopyBuffer(cb, host, sparse, nc, cps);
        VkMemoryBarrier2 mb = {.sType = VK_STRUCTURE_TYPE_MEMORY_BARRIER_2, .srcStageMask = VK_PIPELINE_STAGE_2_COPY_BIT,
            .srcAccessMask = VK_ACCESS_2_TRANSFER_WRITE_BIT, .dstStageMask = VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT,
            .dstAccessMask = VK_ACCESS_2_MEMORY_READ_BIT};
        VkDependencyInfo dep = {.sType = VK_STRUCTURE_TYPE_DEPENDENCY_INFO, .memoryBarrierCount = 1, .pMemoryBarriers = &mb};
        vkCmdPipelineBarrier2(cb, &dep);
        // Read back every resident region's in-pool bytes.
        VkBufferCopy rb[6];
        uint32_t nr = 0;
        for (uint32_t j = 0; j < regions; j++)
            if (resident[j]) {
                VkDeviceSize off = (VkDeviceSize)j * R, len = off + R > pool ? pool - off : R;
                rb[nr++] = (VkBufferCopy){off, off, len};
            }
        vkCmdCopyBuffer(cb, sparse, back, nr, rb);
        CHECK(vkEndCommandBuffer(cb));
        VkCommandBufferSubmitInfo cbi = {.sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_SUBMIT_INFO, .commandBuffer = cb};
        VkSemaphoreSubmitInfo wait = {.sType = VK_STRUCTURE_TYPE_SEMAPHORE_SUBMIT_INFO, .semaphore = bound,
                                      .stageMask = VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT};
        VkSubmitInfo2 si = {.sType = VK_STRUCTURE_TYPE_SUBMIT_INFO_2, .waitSemaphoreInfoCount = 1,
                            .pWaitSemaphoreInfos = &wait, .commandBufferInfoCount = 1, .pCommandBufferInfos = &cbi};
        CHECK(vkQueueSubmit2(q, 1, &si, fence));
        CHECK(vkWaitForFences(dev, 1, &fence, VK_TRUE, UINT64_MAX));
        CHECK(vkResetFences(dev, 1, &fence));
        const uint32_t *got = map[1];
        for (uint32_t j = 0; j < regions; j++) {
            if (!resident[j]) continue;
            VkDeviceSize off = (VkDeviceSize)j * R, len = off + R > pool ? pool - off : R;
            for (VkDeviceSize i = off / 4; i < (off + len) / 4; i++)
                if (got[i] != h[i]) {
                    printf("fail: round %d region %u word %llu: %08x != %08x\n", round, j, (unsigned long long)i, got[i], h[i]);
                    return 1;
                }
        }
    }
    vkDestroyBuffer(dev, sparse, NULL);   // the record frees the buffer first, then its regions' memory
    for (int j = 0; j < 6; j++) if (region_mem[j]) vkFreeMemory(dev, region_mem[j], NULL);
    vkDestroyBuffer(dev, host, NULL), vkDestroyBuffer(dev, back, NULL);
    vkFreeMemory(dev, hm, NULL), vkFreeMemory(dev, bm, NULL);
    vkDestroyFence(dev, fence, NULL);
    vkDestroySemaphore(dev, bound, NULL);
    vkDestroyCommandPool(dev, cp, NULL);
    vkDestroyDevice(dev, NULL);
    if (dm) ((PFN_vkDestroyDebugUtilsMessengerEXT)vkGetInstanceProcAddr(inst, "vkDestroyDebugUtilsMessengerEXT"))(inst, dm, NULL);
    vkDestroyInstance(inst, NULL);
    if (errors) { printf("fail: %d validation errors\n", errors); return 1; }
    puts("ok");
    return 0;
}
'''


def compiler():
    return os.environ.get("CC") or shutil.which("clang") or shutil.which("gcc")


@unittest.skipUnless(compiler() and os.name != "nt" and Path("/usr/include/vulkan/vulkan.h").is_file(),
                     "a C compiler and the Vulkan headers and loader are required")
class PartialMirrorSparseTests(unittest.TestCase):
    def test_sparse_regions_bind_copy_and_read_back(self):
        with tempfile.TemporaryDirectory(prefix="hwaoi-sparse-") as tmp:
            src = Path(tmp) / "fixture.c"
            src.write_text(SRC, encoding="utf-8")
            exe = Path(tmp) / "fixture"
            built = subprocess.run([compiler(), "-O1", "-Wall", "-Wextra", "-Werror", str(src), "-o", str(exe), "-lvulkan"],
                                   capture_output=True, text=True, timeout=120)
            if built.returncode and "lvulkan" in built.stderr:
                self.skipTest("no Vulkan loader to link")
            self.assertEqual(built.returncode, 0, built.stderr)
            layer = any(Path(d).joinpath("VkLayer_khronos_validation.json").is_file()
                        for d in ("/usr/share/vulkan/explicit_layer.d", "/etc/vulkan/explicit_layer.d"))
            ran = subprocess.run([str(exe)] + (["validate"] if layer else []), capture_output=True, text=True, timeout=300)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            if ran.stdout.startswith("skip"):
                self.skipTest(ran.stdout.strip())
            self.assertEqual(ran.stdout.strip().splitlines()[-1], "ok", ran.stdout)


if __name__ == "__main__":
    unittest.main()
