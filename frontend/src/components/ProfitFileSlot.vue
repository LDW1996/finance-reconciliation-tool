<template>
  <div class="file-slot" :class="{ over, invalid: error }" :aria-label="label" role="group"
    @dragover.prevent="over = !disabled" @dragleave="over = false" @drop.prevent="drop">
    <input ref="picker" hidden type="file" :accept="accept" :disabled="disabled" @change="choose">
    <button v-if="!file" type="button" class="pick" :disabled="disabled" @click="picker?.click()">
      <el-icon><Upload /></el-icon>{{ $platformText('选择文件') }}
    </button>
    <template v-else>
      <div class="info">
        <button type="button" class="name" :title="file.name" @click="preview = true">{{ file.name }}</button>
        <small>{{ error || $platformText(saved ? '已上传' : '已选择') }}</small>
      </div>
      <el-button link type="primary" :disabled="disabled" @click="picker?.click()">{{ $platformText('更换') }}</el-button>
      <el-button link type="danger" :disabled="disabled" @click="emit('remove')">{{ $platformText('删除') }}</el-button>
      <el-dialog v-model="preview" :title="label" width="min(440px, 90vw)" append-to-body>
        <div style="overflow-wrap:anywhere">{{ file.name }}</div>
        <p>{{ file.size.toLocaleString() }} B</p>
        <p v-if="error">{{ error }}</p>
      </el-dialog>
    </template>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { Upload } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { platformText } from '../platformLocale'

const props = defineProps<{
  file?: Pick<File, 'name' | 'size'>
  label: string
  accept: string
  disabled: boolean
  error?: string
  saved?: boolean
}>()
const emit = defineEmits<{ choose: [file: File], remove: [] }>()
const picker = ref<HTMLInputElement>()
const over = ref(false)
const preview = ref(false)

function choose(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (file && !props.disabled) emit('choose', file)
}
function drop(event: DragEvent) {
  over.value = false
  if (props.disabled) return
  const files = event.dataTransfer?.files
  if (!files || files.length !== 1) {
    ElMessage.warning(platformText('每个位置请选择一份文件'))
    return
  }
  emit('choose', files[0])
}
</script>

<style scoped>
.file-slot { display:flex; align-items:center; gap:6px; min-height:40px; border-radius:5px; }
.file-slot.over { background:#edf5ff; outline:1px dashed #007aff; }
.file-slot.over > * { pointer-events:none; }
button { font:inherit; background:none; color:inherit; border:0; cursor:pointer; padding:0; }
.pick { display:flex; justify-content:center; align-items:center; gap:6px; padding:0 12px; height:30px; color:#066acf; border:1px solid #c4d8ef; border-radius:5px; }
.pick:hover:not(:disabled) { background:#edf5ff; border-color:#007aff; }
.pick:disabled { cursor:default; opacity:.6; }
.info { min-width:0; flex:1; }
.name { display:block; max-width:100%; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; color:var(--el-text-color-primary); }
.name:hover { text-decoration:underline; }
small { color:#21724f; font-size:12px; }
.invalid { background:#fff7f6; padding-inline:6px; }
.invalid small { color:#bc3e34; }
.el-button + .el-button { margin:0; }
.file-slot .el-button { font-size:12px; }
</style>
