<template>
  <main class="pc-shell">
    <header class="module-header">
      <nav class="function-nav" :aria-label="$platformText('页签切换')">
        <el-menu :default-active="activeTab" mode="horizontal" @select="activeTab = $event">
          <el-menu-item index="data"><el-icon aria-hidden="true"><Upload /></el-icon>{{ $platformText('数据上报') }}</el-menu-item>
          <el-menu-item index="templates"><el-icon aria-hidden="true"><Document /></el-icon>{{ $platformText('模板管理') }}</el-menu-item>
        </el-menu>
      </nav>
      <ModuleTitle class="compact-module-title" :icon="TrendCharts">{{ $platformText('利润中心上报') }}</ModuleTitle>
    </header>
    <el-alert v-if="errorMessage" class="pc-alert" type="error" :title="errorMessage" :closable="false" show-icon />

    <div v-loading="configLoading" class="pc-config">
      <template v-if="activeTab === 'templates'">
        <section class="pc-card">
          <div class="pc-card-head"><h3 class="pc-card-title">{{ $platformText('简表模板管理') }}</h3></div>
          <div class="pc-card-body">
            <p class="pc-hint pc-hint--first">
              {{ $platformText('模板一次上传长期保存，每月上报只需传数据源文件，不必重复上传模板') }}
            </p>
            <el-upload
              ref="templateUploadRef"
              class="pc-upload"
              drag
              multiple
              :auto-upload="false"
              :disabled="templateWorking || running"
              :show-file-list="false"
              accept=".xlsx"
              :on-change="handleTemplateChange"
            >
              <el-icon class="pc-upload-icon"><UploadFilled /></el-icon>
              <div class="pc-upload-text">{{ $platformText('点击或拖拽模板文件到此处上传') }}</div>
              <div class="pc-upload-tip">{{ $platformText('可一次选择多份，按文件名自动匹配到对应利润中心') }}</div>
            </el-upload>

            <table class="pc-table pc-template-table">
              <thead>
                <tr>
                  <th>{{ $platformText('利润中心') }}</th>
                  <th>{{ $platformText('已保存文件') }}</th>
                  <th>{{ $platformText('上传时间') }}</th>
                  <th>{{ $platformText('状态') }}</th>
                  <th>{{ $platformText('操作') }}</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="slot in templates" :key="slot.key">
                  <td>{{ slot.label }}<div class="pc-note">{{ slot.template }}</div></td>
                  <td>{{ slot.uploaded ? slot.stored_name : '—' }}</td>
                  <td>{{ slot.uploaded ? slot.uploaded_at : '—' }}</td>
                  <td>
                    <span :class="slot.uploaded ? 'is-ok' : 'is-bad'">
                      {{ slot.uploaded ? $platformText('已上传') : $platformText('未上传') }}
                    </span>
                  </td>
                  <td class="pc-template-actions">
                    <el-button link type="primary" :disabled="templateWorking || running" @click="pickTemplate(slot.key)">{{ $platformText('更换') }}</el-button>
                    <el-button v-if="slot.uploaded" link type="danger" :disabled="templateWorking || running" @click="handleRemoveTemplate(slot.key)">{{ $platformText('清除') }}</el-button>
                  </td>
                </tr>
              </tbody>
            </table>
            <input
              ref="templateInput"
              class="pc-hidden-input"
              type="file"
              accept=".xlsx"
              @change="onTemplatePicked"
            >
          </div>
        </section>
      </template>

      <template v-else>
        <section class="pc-card">
          <div class="pc-card-body pc-task-bar">
            <div class="pc-task-month">
              <label class="pc-label" for="profit-report-month">{{ $platformText('上报月份') }}</label>
              <el-select id="profit-report-month" v-model="month" class="pc-month" :disabled="running" filterable allow-create default-first-option>
                <el-option v-for="item in monthOptions" :key="item" :label="item" :value="item" />
              </el-select>
              <p v-if="!monthTokens" class="pc-hint pc-hint--warn" role="status">
                {{ $platformText('请选择二月至十二月，或按此格式输入') }} YYYY-MM
              </p>
            </div>
            <div v-if="config && monthTokens" class="pc-task-status" role="status">
              <strong>{{ $platformText('必需报表已齐') }} {{ requiredData.size - missingDataFiles.length }}/{{ requiredData.size }}</strong>
              <span v-if="missingDataFiles.length" class="pc-task-missing">
                {{ $platformText('还缺报表') }} {{ missingDataFiles.length }}
              </span>
              <span v-if="missingTemplates" class="pc-task-missing">
                {{ $platformText('模板未传齐') }}
                <el-button link type="primary" :disabled="templateWorking || running" @click="activeTab = 'templates'">{{ $platformText('去模板管理') }}</el-button>
              </span>
            </div>
            <div class="pc-task-actions">
              <a v-if="result" href="#profit-report-results" @click.prevent="scrollToSection('profit-report-results')">{{ $platformText('查看校验结果') }}</a>
              <el-button type="primary" :loading="running" :disabled="!canRun" @click="handleRun">
                {{ running ? $platformText('执行中') : $platformText('生成结果') }}
              </el-button>
            </div>
          </div>
        </section>

        <section class="pc-card">
          <div class="pc-card-head"><h3 class="pc-card-title">{{ $platformText('按清单上传报表') }}</h3></div>
          <div class="pc-card-body">
            <div v-if="config && monthTokens" class="pc-checklist">
              <section v-for="group in reportChecklist" :key="group.period" class="pc-checklist-group">
                <h4>{{ group.label }} · {{ group.period }}</h4>
                <ul>
                  <li v-for="[key, label] in group.files" :key="key">
                    <span>{{ label }}</span>
                    <el-tag size="small" :type="fileCounts.has(key) ? 'success' : 'warning'">
                      {{ fileCounts.has(key) ? $platformText('已上传') : $platformText('待上传') }}
                    </el-tag>
                  </li>
                </ul>
              </section>
            </div>
            <el-upload
              ref="uploadRef"
              class="pc-upload"
              drag
              multiple
              :auto-upload="false"
              :disabled="running || !config || !monthTokens"
              :show-file-list="false"
              accept=".xlsx,.xls,.xlsm"
              :on-change="handleFileChange"
            >
              <el-icon class="pc-upload-icon"><UploadFilled /></el-icon>
              <div class="pc-upload-text">{{ $platformText('点击或拖拽文件到此处上传') }}</div>
              <div class="pc-upload-tip">{{ $platformText('支持多文件，可多次选择追加') }}</div>
            </el-upload>

            <div class="pc-file-list">
              <div class="pc-subhead">{{ $platformText('已选文件') }}</div>
              <ul v-if="files.length">
                <li v-for="(file, index) in files" :key="index">
                  <div class="pc-file-main">
                    <span class="pc-file-name">{{ file.name }}</span>
                    <span class="pc-file-msg" :class="fileChecks[index]?.ok === false ? 'is-bad' : 'is-ok'">{{ fileChecks[index]?.message }}</span>
                  </div>
                  <el-button link type="primary" :disabled="running" :aria-label="$platformText('移除')" @click="removeFile(index)">{{ $platformText('移除') }}</el-button>
                </li>
              </ul>
              <p v-else class="pc-empty">{{ $platformText('暂无文件') }}</p>
              <el-button v-if="files.length" class="pc-clear" link :disabled="running" @click="files = []">{{ $platformText('清空') }}</el-button>
              <p v-if="files.length && duplicateFiles.length" class="pc-hint pc-hint--warn">
                {{ $platformText('重复上传，仅取第一份') }}：{{ duplicateFiles.join('；') }}
              </p>
            </div>

            <div class="pc-required">
              <div class="pc-subhead">{{ $platformText('必需文件') }}</div>
              <ul>
                <li v-for="(item, index) in config?.required_files || []" :key="index">{{ item }}</li>
              </ul>
              <p v-if="config?.required_files_sample" class="pc-hint">{{ config.required_files_sample }}</p>
              <p v-if="config?.templates_note" class="pc-hint">{{ config.templates_note }}</p>
              <p v-if="config?.optional_reference" class="pc-hint">{{ config.optional_reference }}</p>
            </div>
          </div>
        </section>

        <section class="pc-card">
          <div class="pc-card-head"><h3 class="pc-card-title">{{ $platformText('高管工资录入') }}</h3></div>
          <div class="pc-card-body">
            <div class="pc-field">
              <p class="pc-hint">{{ $platformText('三个口径分别录入，严禁互相复用；留空则该口径重分类无法验收') }}</p>
              <div class="pc-salary-grid">
                <div v-for="region in execRegions" :key="region.key" class="pc-salary-item">
                  <label class="pc-label">{{ region.label }}</label>
                  <label class="pc-salary-sub">{{ $platformText('当月') }}</label>
                  <el-input-number v-model="execInputs[region.key].month" class="pc-salary-input" :controls="false" :min="0" :disabled="running" />
                  <label class="pc-salary-sub">{{ $platformText('本年累计') }}</label>
                  <el-input-number v-model="execInputs[region.key].accum" class="pc-salary-input" :controls="false" :min="0" :disabled="running" />
                  <label class="pc-salary-sub">{{ $platformText('上年同期累计') }}</label>
                  <el-input-number v-model="execInputs[region.key].prev_accum" class="pc-salary-input" :controls="false" :min="0" :disabled="running" />
                </div>
              </div>
            </div>

          </div>
        </section>
      </template>
    </div>

    <section v-if="result && activeTab === 'data'" id="profit-report-results" class="pc-results" tabindex="-1">
      <div class="pc-result-head">
        <span class="pc-status" :class="allPassed ? 'is-pass' : 'is-fail'">
          {{ allPassed ? $platformText('校验通过') : $platformText('校验未通过') }}
        </span>
        <el-button type="primary" :icon="Download" :loading="downloading" @click="handleDownload">{{ $platformText('下载结果包') }}</el-button>
      </div>
      <p v-if="downloadError" class="pc-hint pc-hint--warn" role="status">{{ downloadError }}</p>

      <section class="pc-card pc-table-card">
        <div class="pc-card-head"><h3 class="pc-card-title">{{ $platformText('校验项') }}</h3></div>
        <table class="pc-table">
          <thead>
            <tr>
              <th>{{ $platformText('名称') }}</th>
              <th>{{ $platformText('范围') }}</th>
              <th>{{ $platformText('合计') }}</th>
              <th>{{ $platformText('印尼基准') }}</th>
              <th>{{ $platformText('差额') }}</th>
              <th>{{ $platformText('判定') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(check, index) in result.checks" :key="index">
              <td>
                {{ check.name }}
                <div v-if="check.note" class="pc-note">{{ check.note }}</div>
              </td>
              <td>{{ check.scope }}</td>
              <td class="pc-num">{{ formatNumber(check.sum) }}</td>
              <td class="pc-num">{{ formatNumber(check.benchmark) }}</td>
              <td class="pc-num" :class="check.delta === 0 ? 'is-ok' : 'is-bad'">{{ formatNumber(check.delta) }}</td>
              <td><span :class="checkStatusClass(check)">{{ $platformText(checkStatusText(check)) }}</span></td>
            </tr>
          </tbody>
        </table>
        <p v-if="!result.checks.length" class="pc-empty">{{ $platformText('暂无记录') }}</p>
      </section>

      <section class="pc-card pc-table-card">
        <div class="pc-card-head pc-card-head--row">
          <h3 class="pc-card-title">{{ $platformText('逐格比对') }}</h3>
          <el-radio-group v-model="diffFilter" size="small">
            <el-radio-button value="mismatch">{{ $platformText('仅显示不匹配') }}</el-radio-button>
            <el-radio-button value="all">{{ $platformText('显示全部') }}</el-radio-button>
          </el-radio-group>
        </div>
        <table class="pc-table">
          <thead>
            <tr>
              <th>{{ $platformText('地区') }}</th>
              <th>{{ $platformText('工作表') }}</th>
              <th>{{ $platformText('单元格') }}</th>
              <th>{{ $platformText('期望值') }}</th>
              <th>{{ $platformText('实际值') }}</th>
              <th>{{ $platformText('匹配') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(diff, index) in filteredDiffs" :key="index">
              <td>{{ diff.region }}</td>
              <td>{{ diff.sheet }}</td>
              <td>{{ diff.cell }}</td>
              <td class="pc-num">{{ diff.expected }}</td>
              <td class="pc-num">{{ diff.actual }}</td>
              <td><span :class="diff.match ? 'is-ok' : 'is-bad'">{{ diff.match ? $platformText('匹配') : $platformText('不匹配') }}</span></td>
            </tr>
          </tbody>
        </table>
        <p v-if="!filteredDiffs.length" class="pc-empty">{{ $platformText('暂无记录') }}</p>
      </section>

      <section v-if="result.warnings.length" class="pc-card">
        <div class="pc-card-head"><h3 class="pc-card-title">{{ $platformText('校验提示') }}</h3></div>
        <ul class="pc-notes"><li v-for="(warning, index) in result.warnings" :key="index">{{ warning }}</li></ul>
      </section>
    </section>
    <p v-else-if="!configLoading && activeTab === 'data'" class="pc-placeholder">{{ $platformText('执行后显示校验结果') }}</p>
  </main>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import ModuleTitle from '../components/ModuleTitle.vue'
import { Document, Download, TrendCharts, Upload, UploadFilled } from '@element-plus/icons-vue'
import type { UploadFile, UploadInstance } from 'element-plus'
import { platformText } from '../platformLocale'
import { downloadBlob } from '../services/api'
import {
  profitCenterApi,
  type ProfitCenterCheck,
  type ProfitCenterConfig,
  type ProfitCenterRunResult,
  type ProfitCenterTemplateSlot,
} from '../services/profitCenter'

const uploadRef = ref<UploadInstance>()
const templateUploadRef = ref<UploadInstance>()
const templateInput = ref<HTMLInputElement>()
const config = ref<ProfitCenterConfig | null>(null)
const configLoading = ref(true)
const running = ref(false)
const downloading = ref(false)
const downloadError = ref('')
const errorMessage = ref('')
const files = ref<File[]>([])
const month = ref('2026-08')
interface ExecSalaryTriple { month: number | null; accum: number | null; prev_accum: number | null }
const execInputs = reactive<Record<string, ExecSalaryTriple>>({})
const diffFilter = ref<'mismatch' | 'all'>('mismatch')
const result = ref<ProfitCenterRunResult | null>(null)

const activeTab = ref<'data' | 'templates'>('data')
const templates = ref<ProfitCenterTemplateSlot[]>([])
const templateWorking = ref(false)
const pendingTemplateKey = ref('')

watch(() => config.value?.month, value => { if (value) month.value = value })
const monthOptions = computed(() => {
  const list = config.value?.months ?? []
  return list.includes(month.value) ? list : [month.value, ...list]
})
const execRegions = computed(() => (config.value?.regions ?? []).filter(region => region.has_exec_salary))
watch(execRegions, regions => {
  for (const region of regions) {
    if (!execInputs[region.key]) {
      execInputs[region.key] = { month: null, accum: null, prev_accum: null }
    }
  }
}, { immediate: true })
const missingTemplates = computed(() => templates.value.length > 0 && templates.value.some(slot => !slot.uploaded))
const allPassed = computed(() => (result.value?.checks ?? []).every(
  check => !check.unverified && (check.pass || check.delta === 0)
))
const filteredDiffs = computed(() => {
  const diffs = result.value?.diffs ?? []
  return diffFilter.value === 'all' ? diffs : diffs.filter(diff => !diff.match)
})

interface FileCheck {
  ok: boolean
  message: string
  key?: string
}

const monthTokens = computed(() => {
  const m = /^(\d{4})-(\d{1,2})$/.exec(month.value.trim())
  if (!m) return null
  const year = Number(m[1])
  const mon = Number(m[2])
  if (mon < 2 || mon > 12) return null
  const pad = (v: number) => String(v).padStart(2, '0')
  return { period: `${year}${pad(mon)}`, prevPeriod: `${year}${pad(mon - 1)}` }
})

const regions = computed(() => config.value?.regions ?? [])

// Filename keywords are data, not UI text: keep them as unicode escapes so the
// text catalog checker does not pick them up as untranslated UI literals.
const TEMPLATE_PREFIX = /^\u529e\u4e8b\u5904\u7b80\u8868/
const INDONESIA_KEY = '\u7269\u6d41\u5370\u5c3c'
const OUTSOURCING_KEY = '\u5916\u5305\u670d\u52a1\u6210\u672c'

const requiredData = computed(() => {
  const tokens = monthTokens.value
  const requirements = new Map<string, string>()
  if (!tokens) return requirements
  for (const region of regions.value) {
    requirements.set(`${region.key}:${tokens.prevPeriod}`, `${region.label} ${platformText('上月源报表')} ${tokens.prevPeriod}`)
    requirements.set(`${region.key}:${tokens.period}`, `${region.label} ${platformText('本月源报表')} ${tokens.period}`)
  }
  requirements.set('indonesia', `${platformText('印尼汇总表')} ${tokens.period}`)
  return requirements
})

const reportChecklist = computed(() => {
  const tokens = monthTokens.value
  if (!tokens) return []
  const entries = [...requiredData.value]
  return [
    { label: platformText('上月'), period: tokens.prevPeriod, files: entries.filter(([key]) => key.endsWith(`:${tokens.prevPeriod}`)) },
    { label: platformText('本月'), period: tokens.period, files: entries.filter(([key]) => key === 'indonesia' || key.endsWith(`:${tokens.period}`)) },
  ]
})

const fileChecks = computed<FileCheck[]>(() => {
  const tokens = monthTokens.value
  return files.value.map(file => {
    const name = file.name
    const modernWorkbook = /\.xls[xm]$/i.test(name)
    if (!file.size) return { ok: false, message: platformText('空文件，已忽略') }
    if (regions.value.some(region => region.template === name)) {
      return { ok: false, message: platformText('模板文件由模板管理统一维护，本次忽略') }
    }
    if (TEMPLATE_PREFIX.test(name) && modernWorkbook) {
      const region = regions.value.find(item => name.includes(item.label))
      return region
        ? { ok: true, key: `reference:${region.key}`, message: `${region.label} ${platformText('财务手工比对版')}` }
        : { ok: false, message: platformText('简表文件名未识别到地区，已忽略') }
    }
    if (name.includes(INDONESIA_KEY)) {
      if (!modernWorkbook) {
        return { ok: false, message: `${platformText('印尼汇总表需为')} .xlsx / .xlsm ${platformText('格式，已忽略')}` }
      }
      if (!tokens || !name.includes(tokens.period)) {
        return { ok: false, message: tokens ? `${platformText('文件名月份应为')} ${tokens.period}` : platformText('请先选择有效上报月份') }
      }
      return { ok: true, key: 'indonesia', message: platformText('印尼汇总表') }
    }
    const region = regions.value.find(item => name.includes(item.report_stem))
    if (region) {
      if (!tokens) return { ok: false, message: platformText('请先选择有效上报月份') }
      const period = [tokens.period, tokens.prevPeriod].find(token => name.includes(token))
      if (!period) {
        return { ok: false, message: `${platformText('文件名月份应为')} ${tokens.prevPeriod} / ${tokens.period}` }
      }
      const role = period === tokens.period ? platformText('本月源报表') : platformText('上月源报表')
      return { ok: true, key: `${region.key}:${period}`, message: `${region.label} ${role}` }
    }
    if (name.includes(OUTSOURCING_KEY) && /\.xlsx$/i.test(name)) {
      return { ok: false, message: platformText('外包成本表无需上传，模板缓存已含其数值') }
    }
    return { ok: false, message: platformText('无法识别，将被忽略') }
  })
})

const fileCounts = computed(() => {
  const counts = new Map<string, number>()
  for (const check of fileChecks.value) {
    if (check.key) counts.set(check.key, (counts.get(check.key) ?? 0) + 1)
  }
  return counts
})

const duplicateFiles = computed(() => {
  const duplicates = new Map<string, string>()
  for (const check of fileChecks.value) {
    if (check.key && (fileCounts.value.get(check.key) ?? 0) > 1) {
      duplicates.set(check.key, requiredData.value.get(check.key) ?? check.message)
    }
  }
  return [...duplicates.values()]
})

const missingDataFiles = computed(() => [...requiredData.value]
  .filter(([key]) => !fileCounts.value.has(key))
  .map(([, message]) => message),
)

const canRun = computed(() => !!config.value && !!monthTokens.value
  && templates.value.length === regions.value.length && !missingTemplates.value
  && !missingDataFiles.value.length && !templateWorking.value && !running.value)

function scrollToSection(id: string) {
  const section = document.getElementById(id)
  section?.focus({ preventScroll: true })
  section?.scrollIntoView({ block: 'start' })
}

function handleFileChange(uploadFile: UploadFile) {
  const raw = uploadFile.raw
  if (raw) files.value.push(raw)
  uploadRef.value?.clearFiles()
}
function removeFile(index: number) {
  files.value.splice(index, 1)
}
function formatNumber(value: number) {
  return Number(value ?? 0).toLocaleString('en-US')
}
function checkPassed(check: ProfitCenterCheck) {
  return !check.unverified && (check.pass || check.delta === 0)
}
function checkStatusClass(check: ProfitCenterCheck) {
  if (check.unverified) return 'is-pending'
  return checkPassed(check) ? 'is-ok' : 'is-bad'
}
function checkStatusText(check: ProfitCenterCheck) {
  if (check.unverified) return '待补录'
  return checkPassed(check) ? '通过' : '未通过'
}
function readError(error: unknown): string {
  const data = (error as { response?: { data?: unknown } })?.response?.data
  let detail: unknown = data
  if (typeof data === 'string') {
    try { detail = (JSON.parse(data) as { detail?: string }).detail ?? data } catch { /* keep raw text */ }
  } else if (data && typeof data === 'object' && 'detail' in data) {
    detail = (data as { detail?: string }).detail
  }
  if (typeof detail === 'string' && detail.trim()) return detail
  return platformText('请求失败，请稍后重试')
}

async function loadConfig() {
  configLoading.value = true
  try {
    config.value = await profitCenterApi.config()
  } catch (error) {
    errorMessage.value = readError(error)
  } finally {
    configLoading.value = false
  }
}

async function refreshTemplates() {
  try {
    templates.value = await profitCenterApi.listTemplates()
  } catch (error) {
    errorMessage.value = readError(error)
  }
}

async function doUploadTemplates(list: File[], targetKey?: string) {
  if (!list.length || templateWorking.value || running.value) return
  errorMessage.value = ''
  templateWorking.value = true
  try {
    templates.value = await profitCenterApi.uploadTemplates(list, targetKey)
  } catch (error) {
    errorMessage.value = readError(error)
  } finally {
    templateWorking.value = false
  }
}

function handleTemplateChange(_uploadFile: UploadFile, uploadFiles: UploadFile[]) {
  const filesToUpload = uploadFiles.flatMap(file => file.raw ? [file.raw] : [])
  templateUploadRef.value?.clearFiles()
  void doUploadTemplates(filesToUpload)
}

function pickTemplate(key: string) {
  pendingTemplateKey.value = key
  templateInput.value?.click()
}

function onTemplatePicked(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  const targetKey = pendingTemplateKey.value
  pendingTemplateKey.value = ''
  input.value = ''
  if (file && targetKey) void doUploadTemplates([file], targetKey)
}

async function handleRemoveTemplate(key: string) {
  errorMessage.value = ''
  templateWorking.value = true
  try {
    templates.value = await profitCenterApi.deleteTemplate(key)
  } catch (error) {
    errorMessage.value = readError(error)
  } finally {
    templateWorking.value = false
  }
}

async function handleRun() {
  if (!canRun.value) return
  errorMessage.value = ''
  downloadError.value = ''
  result.value = null
  running.value = true
  const execSalaries: Record<string, { month: number | null; accum: number | null; prev_accum: number | null }> = {}
  for (const region of execRegions.value) {
    const triple = execInputs[region.key]
    if (!triple) continue
    const pick = (v: number | null | undefined) =>
      typeof v === 'number' && Number.isFinite(v) ? v : null
    execSalaries[region.key] = {
      month: pick(triple.month), accum: pick(triple.accum), prev_accum: pick(triple.prev_accum),
    }
  }
  try {
    result.value = await profitCenterApi.run(files.value, month.value, execSalaries)
  } catch (error) {
    errorMessage.value = readError(error)
  } finally {
    running.value = false
  }
}

async function handleDownload() {
  const job = result.value
  if (!job || downloading.value) return
  downloadError.value = ''
  downloading.value = true
  try {
    const blob = await profitCenterApi.download(job.job_id)
    downloadBlob(blob, job.download_name || `profit-center-${job.job_id}.zip`)
  } catch (error) {
    if (result.value !== job) return
    const status = (error as { response?: { status?: number } })?.response?.status
    downloadError.value = status === 404
      ? platformText('结果包不存在或已过期，请重新生成')
      : readError(error)
  } finally {
    downloading.value = false
  }
}

onMounted(() => {
  void loadConfig()
  void refreshTemplates()
})
</script>

<style scoped>
.pc-shell { padding: 16px 32px 48px; }
.pc-alert { margin-bottom: 20px; }
.pc-config { display: grid; grid-template-columns: minmax(0, 1.05fr) minmax(0, 1fr); gap: 24px; align-items: start; }
.pc-config > .pc-card { grid-column: 1 / -1; }
.pc-card { background: var(--surface); border: 1px solid var(--border); border-radius: 10px; overflow: hidden; }
.pc-card-head { padding: 16px 22px; border-bottom: 1px solid var(--border); }
.pc-card-head--row { display: flex; align-items: center; justify-content: space-between; gap: 16px; flex-wrap: wrap; }
.pc-card-title { margin: 0; font-size: 15px; font-weight: 650; color: var(--el-text-color-primary); }
.pc-card-body { padding: 22px; }
.pc-upload :deep(.el-upload) { width: 100%; }
.pc-upload :deep(.el-upload-dragger) {
  min-height: 170px; padding: 24px; display: flex; flex-direction: column;
  align-items: center; justify-content: center; border: 1px dashed #94baf3;
  border-radius: 8px; background: #f8fbff;
  transition: background-color 160ms ease, border-color 160ms ease;
}
.pc-upload :deep(.el-upload-dragger:hover) { background: #edf5fd; border-color: #0066cc; }
.pc-upload-icon { color: #0066cc; font-size: 38px; }
.pc-upload-text { margin-top: 12px; font-size: 15px; font-weight: 600; }
.pc-upload-tip { margin-top: 8px; color: var(--ink-muted); font-size: 13px; }
.pc-subhead { margin: 20px 0 10px; font-size: 13px; font-weight: 600; color: #465566; }
.pc-file-list ul, .pc-required ul, .pc-notes { margin: 0; padding-left: 18px; font-size: 13px; line-height: 1.9; color: var(--el-text-color-regular); }
.pc-file-list ul { padding-left: 0; list-style: none; }
.pc-file-list li { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 6px 0; border-bottom: 1px solid var(--el-border-color-lighter); }
.pc-file-name { overflow-wrap: anywhere; }
.pc-file-main { flex: 1; min-width: 0; }
.pc-file-msg { display: block; font-size: 12px; font-weight: 400; }
.pc-empty { padding: 8px 0; margin: 0; color: var(--ink-muted); font-size: 13px; }
.pc-clear { margin-top: 10px; }
.pc-field + .pc-field { margin-top: 8px; }
.pc-label { display: block; margin-bottom: 8px; font-size: 13px; font-weight: 600; color: #465566; }
.pc-month { width: min(100%, 240px); }
.pc-checklist { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 260px), 1fr)); gap: 16px; margin-bottom: 16px; }
.pc-checklist-group { padding: 14px 16px; border: 1px solid var(--border); border-radius: 8px; }
.pc-checklist-group h4 { margin: 0 0 8px; }
.pc-checklist-group ul { list-style: none; margin: 0; padding: 0; }
.pc-checklist-group li { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 5px 0; font-size: 13px; }
.pc-hint { margin: 14px 0 0; color: var(--ink-muted); font-size: 13px; line-height: 1.6; }
.pc-hint--first { margin: 0 0 16px; }
.pc-hint--warn { color: #c0392b; }
.pc-hint--warn .el-button { margin-left: 6px; }
.pc-field .pc-hint { margin: 0 0 14px; }
.pc-salary-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; }
.pc-salary-item { display: flex; flex-direction: column; gap: 6px; }
.pc-salary-sub { font-size: 12px; color: #5b6b7c; }
.pc-salary-input { width: 100%; }
.pc-task-bar { display: flex; align-items: end; flex-wrap: wrap; gap: 14px 24px; padding-block: 16px; }
.pc-task-month { flex: 0 1 200px; max-width: 100%; }
.pc-task-status, .pc-task-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 14px; min-height: 32px; font-size: 13px; }
.pc-task-status { color: var(--ink-muted); }
.pc-task-status strong { color: var(--el-text-color-primary); }
.pc-task-missing { color: #9b5c00; }
.pc-task-actions { margin-inline-start: auto; }
.pc-task-actions a { color: var(--el-color-primary); }
.pc-task-actions .el-button { font-weight: 600; }
#profit-report-results { scroll-margin-top: 16px; }
.pc-results { margin-top: 28px; display: flex; flex-direction: column; gap: 20px; }
.pc-result-head { display: flex; align-items: center; justify-content: space-between; gap: 16px; }
.pc-status { font-size: 15px; font-weight: 650; }
.pc-status.is-pass { color: #0066cc; }
.pc-status.is-fail { color: #c0392b; }
.pc-table { width: 100%; border-collapse: collapse; font-size: 13px; }
.pc-table th { padding: 12px 22px; background: #f5f7fa; text-align: left; font-weight: 600; color: #465566; white-space: nowrap; }
.pc-table td { padding: 12px 22px; border-top: 1px solid var(--el-border-color-lighter); color: var(--el-text-color-regular); }
.pc-template-table { margin-top: 20px; }
.pc-template-actions { white-space: nowrap; }
.pc-template-actions .el-button + .el-button { margin-left: 8px; }
.pc-hidden-input { display: none; }
.pc-num { font-variant-numeric: tabular-nums; }
.pc-note { margin-top: 4px; color: var(--ink-muted); font-size: 12px; }
.is-ok { color: #0066cc; font-weight: 600; }
.is-bad { color: #c0392b; font-weight: 600; }
.is-pending { color: #b26a00; font-weight: 600; }
.pc-table-card .pc-empty { padding: 16px 22px; }
.pc-notes { padding: 18px 22px 20px 40px; }
.pc-placeholder { margin: 28px 0 0; color: var(--ink-muted); font-size: 14px; }
@media (max-width: 960px) { .pc-config { grid-template-columns: 1fr; } }
@media (max-width: 600px) {
  .pc-shell { padding: 20px 16px 36px; }
  .pc-salary-grid { grid-template-columns: 1fr; }
  .pc-table th, .pc-table td { padding: 10px 12px; }
}
</style>
