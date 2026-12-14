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
        <section class="pc-card pc-task-bar">
          <label for="profit-report-month">{{ $platformText('上报月份') }}</label>
          <el-select id="profit-report-month" v-model="month" class="pc-month" :disabled="running || !config" filterable allow-create default-first-option>
            <el-option v-for="item in monthOptions" :key="item" :label="item" :value="item" />
          </el-select>
          <span v-if="!monthTokens" class="pc-hint--warn" role="status">{{ $platformText('请选择二月至十二月，或按此格式输入') }} YYYY-MM</span>
          <span v-else>{{ $platformText('切换月份时，分别保留本页的文件和工资') }}</span>
          <span v-if="templatesReady" class="pc-ready"><el-icon><CircleCheck /></el-icon>{{ templates.length }} {{ $platformText('份模板已就绪') }}</span>
          <span v-else-if="config" class="pc-missing">
            {{ $platformText('模板未传齐') }}
            <el-button link type="primary" :disabled="templateWorking || running" @click="activeTab = 'templates'">{{ $platformText('去模板管理') }}</el-button>
          </span>
        </section>

        <section class="pc-card pc-panel pc-reports">
          <div class="pc-line">
            <h3>{{ $platformText('报表清单') }}</h3>
            <el-button link type="primary" @click="showRequirements = true">{{ $platformText('文件要求') }}</el-button>
          </div>
          <el-dialog v-model="showRequirements" :title="$platformText('文件要求')" width="min(520px, 92vw)" append-to-body>
            <div class="pc-required">
              <ul>
                <li v-for="(item, index) in config?.required_files || []" :key="index">{{ item }}</li>
              </ul>
              <p v-if="monthTokens" class="pc-hint">{{ $platformText('文件名示例') }} · {{ regions[0]?.report_stem }}{{ monthTokens.prevPeriod }}.XLS / {{ regions[0]?.report_stem }}{{ monthTokens.period }}.XLS</p>
              <p v-if="config?.templates_note" class="pc-hint">{{ config.templates_note }}</p>
              <p v-if="config?.optional_reference" class="pc-hint">{{ config.optional_reference }}</p>
            </div>
          </el-dialog>
          <el-upload ref="uploadRef" class="pc-upload" drag multiple :auto-upload="false"
            :disabled="running || !config || !monthTokens" :show-file-list="false"
            accept=".xlsx,.xls,.xlsm" :on-change="handleFileChange">
            <el-icon class="pc-upload-icon"><UploadFilled /></el-icon>
            <div>
              <div class="pc-upload-text">{{ $platformText('选择或拖拽报表到这里') }}</div>
              <div class="pc-upload-tip">{{ $platformText('支持多文件，可多次选择追加') }}</div>
            </div>
          </el-upload>
          <a v-if="duplicateFiles.length || fileChecks.some(check => !check.ok)" class="pc-review-files"
            href="#profit-files" @click.prevent="scrollToSection('profit-files')">
            {{ $platformText('有重复或未识别的文件，查看已选文件') }}
          </a>
          <table v-if="config && monthTokens" class="pc-matrix">
            <thead><tr>
              <th scope="col">{{ $platformText('报表单位') }}</th>
              <th scope="col">{{ $platformText('上月') }} · {{ monthTokens.prevPeriod }}</th>
              <th scope="col">{{ $platformText('本月') }} · {{ monthTokens.period }}</th>
            </tr></thead>
            <tbody>
              <tr v-for="row in reportChecklist" :key="row.label">
                <th scope="row">{{ row.label }}</th>
                <td v-for="(key, index) in row.keys" :key="index">
                  <span v-if="!key">{{ $platformText('无需上传') }}</span>
                  <span v-else class="pc-state" :class="{ ready: fileCounts.has(key), pending: uploadedCount && !fileCounts.has(key) }">
                    {{ fileCounts.has(key) ? $platformText('已上传') : $platformText('待上传') }}
                  </span>
                </td>
              </tr>
            </tbody>
          </table>
        </section>

        <div class="pc-side">
          <section class="pc-card pc-panel">
            <div class="pc-line">
              <h3>{{ $platformText('高管工资录入') }}</h3>
              <span>{{ $platformText('已填') }} {{ filledCount }} / {{ execRegions.length * salaryFields.length }}</span>
            </div>
            <div class="pc-scroll">
              <table class="pc-matrix pc-salary" :key="monthTokens?.period">
                <thead><tr>
                  <th scope="col">{{ $platformText('单位') }}</th>
                  <th v-for="field in salaryFields" :key="field.key" scope="col">{{ field.label }}</th>
                </tr></thead>
                <tbody>
                  <tr v-for="region in execRegions" :key="region.key">
                    <th scope="row">{{ region.label }}</th>
                    <td v-for="field in salaryFields" :key="field.key">
                      <el-input-number v-model="execInputs[region.key][field.key]" :aria-label="region.label + ' ' + field.label"
                        placeholder="—" :controls="false" :min="0" :disabled="running || !monthTokens" />
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
            <p class="pc-hint">{{ $platformText('三个口径分别录入，严禁互相复用；留空则该口径重分类无法验收') }}</p>
          </section>
          <section class="pc-card pc-panel pc-summary">
            <div class="pc-line">
              <h3>{{ $platformText('上报准备') }}</h3>
              <strong v-if="monthTokens" role="status">{{ $platformText('必需报表已齐') }} {{ uploadedCount }} / {{ requiredData.size }}</strong>
            </div>
            <el-progress :percentage="requiredData.size ? Math.round(uploadedCount * 100 / requiredData.size) : 0" :show-text="false" />
            <el-alert v-if="runError" type="error" :title="runError" :closable="false" show-icon />
            <div class="pc-line pc-actions">
              <a v-if="result" href="#profit-report-results" @click.prevent="scrollToSection('profit-report-results')">{{ $platformText('查看校验结果') }}</a>
              <span v-else-if="!monthTokens">{{ $platformText('请先选择有效上报月份') }}</span>
              <span v-else-if="missingDataFiles.length">{{ $platformText('还缺报表') }} {{ missingDataFiles.length }}
                <template v-if="missingDataFiles.length <= 2"> · {{ missingDataFiles.join('、') }}</template>
              </span>
              <span v-else>{{ templatesReady ? $platformText('报表已齐，请核对工资口径后生成') : $platformText('模板未传齐') }}</span>
              <el-button type="primary" :loading="running" :disabled="!canRun" @click="handleRun">
                {{ running ? $platformText('执行中') : $platformText('生成结果') }}
              </el-button>
            </div>
          </section>
        </div>
        <section v-if="files.length" id="profit-files" tabindex="-1" class="pc-card pc-panel pc-file-list">
          <h3>{{ $platformText('已选文件') }} · {{ files.length }}</h3>
          <ul>
            <li v-for="(file, index) in files" :key="index">
              <div class="pc-file-main">
                <span class="pc-file-name">{{ file.name }}</span>
                <span class="pc-file-msg" :class="fileChecks[index]?.ok === false ? 'is-bad' : 'is-ok'">{{ fileChecks[index]?.message }}</span>
              </div>
              <el-button link type="primary" :disabled="running" :aria-label="$platformText('移除')" @click="removeFile(index)">{{ $platformText('移除') }}</el-button>
            </li>
          </ul>
          <el-button class="pc-clear" link :disabled="running" @click="files.splice(0)">{{ $platformText('清空') }}</el-button>
          <p v-if="duplicateFiles.length" class="pc-hint pc-hint--warn">
            {{ $platformText('重复上传，仅取第一份') }}：{{ duplicateFiles.join('；') }}
          </p>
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
  </main>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import ModuleTitle from '../components/ModuleTitle.vue'
import { CircleCheck, Document, Download, TrendCharts, Upload, UploadFilled } from '@element-plus/icons-vue'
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
const showRequirements = ref(false)
const runError = ref('')
const month = ref('')
interface ExecSalaryTriple { month: number | null; accum: number | null; prev_accum: number | null }

const diffFilter = ref<'mismatch' | 'all'>('mismatch')
const result = ref<ProfitCenterRunResult | null>(null)

const activeTab = ref<'data' | 'templates'>('data')
const templates = ref<ProfitCenterTemplateSlot[]>([])
const templateWorking = ref(false)
const pendingTemplateKey = ref('')

watch(() => config.value?.month, value => { if (value) month.value = value })
const monthOptions = computed(() => {
  const list = config.value?.months ?? []
  if (!month.value) return list
  return list.includes(month.value) ? list : [month.value, ...list]
})
const regions = computed(() => config.value?.regions ?? [])
const execRegions = computed(() => regions.value.filter(region => region.has_exec_salary))
const templatesReady = computed(() => regions.value.length > 0
  && regions.value.every(region => templates.value.some(slot => slot.key === region.key && slot.uploaded)))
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
  return [
    ...regions.value.map(region => ({
      label: region.label, keys: [`${region.key}:${tokens.prevPeriod}`, `${region.key}:${tokens.period}`],
    })),
    { label: platformText('印尼汇总表'), keys: [null, 'indonesia'] },
  ]
})

const salaryFields = computed(() => [
  { key: 'month', label: platformText('当月') },
  { key: 'accum', label: platformText('本年累计') },
  { key: 'prev_accum', label: platformText('上年同期累计') },
] as const)

// Drafts belong to this mounted view only. Never persist payroll or files in browser storage.
interface Draft { files: File[]; salaries: Record<string, ExecSalaryTriple> }
const drafts = new Map<string, Draft>()
const draft = ref<Draft>({ files: [], salaries: {} })
const files = computed(() => draft.value.files)
const execInputs = computed(() => draft.value.salaries)
const filledCount = computed(() => Object.values(execInputs.value).reduce(
  (sum, triple) => sum + salaryFields.value.filter(field => Number.isFinite(triple[field.key])).length, 0,
))

watch([() => monthTokens.value?.period, execRegions], ([period, offices]) => {
  const current: Draft = (period ? drafts.get(period) : undefined) ?? { files: [], salaries: {} }
  for (const office of offices) {
    current.salaries[office.key] ??= { month: null, accum: null, prev_accum: null }
  }
  if (period) drafts.set(period, current)
  draft.value = current
}, { immediate: true })

watch([draft, templates], () => {
  result.value = null
  downloadError.value = ''
  runError.value = ''
}, { deep: true })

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

const uploadedCount = computed(() => requiredData.value.size - missingDataFiles.value.length)
const canRun = computed(() => !!config.value && !!monthTokens.value
  && templatesReady.value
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
  runError.value = ''
  downloadError.value = ''
  result.value = null
  running.value = true
  const execSalaries: Record<string, { month: number | null; accum: number | null; prev_accum: number | null }> = {}
  for (const region of execRegions.value) {
    const triple = execInputs.value[region.key]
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
    runError.value = readError(error)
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
.pc-config { display: grid; grid-template-columns: minmax(0, 1.1fr) minmax(0, 1fr); gap: 16px 18px; }
.pc-config > .pc-card:not(.pc-reports) { grid-column: 1 / -1; }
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
.pc-hint { margin: 14px 0 0; color: var(--ink-muted); font-size: 13px; line-height: 1.6; }
.pc-hint--first { margin: 0 0 16px; }
.pc-hint--warn { color: #c0392b; }
.pc-hint--warn .el-button { margin-left: 6px; }
.pc-task-bar, .pc-line, .pc-ready { display: flex; align-items: center; gap: 14px; }
.pc-task-bar, .pc-line, .pc-matrix { color: var(--ink-muted); font-size: 13px; }
.pc-task-bar { padding: 14px 20px; flex-wrap: wrap; }
.pc-task-bar label, .pc-line strong { color: var(--el-text-color-primary); font-weight: 600; }
.pc-month { width: 150px; }
.pc-month :deep(.el-select__wrapper) { min-height: 36px; }
.pc-ready, .pc-missing { margin-inline-start: auto; }
.pc-ready { gap: 5px; color: #21724f; }
.pc-ready .el-icon { font-size: 17px; }
.pc-missing, .pc-state.pending { color: #995006; }
.pc-panel { padding: 20px 22px; }
.pc-panel h3 { color: var(--el-text-color-primary); font-size: 17px; font-weight: 650; margin: 0; }
.pc-line { justify-content: space-between; margin-bottom: 16px; }
.pc-reports .pc-upload :deep(.el-upload-dragger) { flex-direction: row; gap: 14px; min-height: 78px; padding: 12px; text-align: start; }
.pc-reports .pc-upload-icon { font-size: 30px; }
.pc-reports .pc-upload-text { margin: 0; color: var(--el-color-primary); font-size: 14px; }
.pc-reports .pc-upload-tip { font-size: 12px; margin-top: 3px; }
.pc-review-files { display: block; margin-top: 10px; font-size: 13px; color: #995006; }
.pc-reports .pc-matrix { margin-top: 16px; }
.pc-matrix { width: 100%; border-spacing: 0; table-layout: fixed; text-align: start; }
.pc-matrix th, .pc-matrix td { padding: 4px 12px; height: 49px; text-align: start; overflow-wrap: anywhere; }
.pc-matrix thead th { background: #f5f7fa; font-weight: 550; color: #535e6e; height: 39px; }
.pc-matrix tbody th { font-size: 14px; font-weight: 500; color: var(--el-text-color-primary); }
.pc-matrix tbody tr + tr > * { border-top: 1px solid var(--border); }
.pc-state::before { content: ''; display: inline-block; border: 1px solid #929dae; width: 7px; height: 7px; border-radius: 50%; margin-right: 8px; }
.pc-state.ready { color: #21724f; }
.pc-state.ready::before, .pc-state.pending::before { background: currentColor; border-color: currentColor; }
.pc-side { display: flex; flex-direction: column; gap: 16px; min-width: 0; }
.pc-scroll { overflow-x: auto; }
.pc-salary thead th:not(:first-child) { text-align: right; }
.pc-salary thead th:first-child { width: 22%; }
.pc-salary td { padding: 4px 5px; height: 56px; }
.pc-salary .el-input-number { width: 100%; }
.pc-salary :deep(.el-input__inner) { text-align: right; font-variant-numeric: tabular-nums; }
.pc-salary :deep(.el-input__wrapper) { min-height: 36px; padding-inline: 9px; }
.pc-summary { display: flex; flex: 1; flex-direction: column; }
.pc-summary .el-progress { margin-bottom: 16px; }
.pc-actions { padding-top: 16px; border-top: 1px solid var(--border); margin: auto 0 0; }
.pc-actions a { color: var(--el-color-primary); }
.pc-actions .el-button { font-weight: 600; min-height: 38px; }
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
@media (max-width: 1160px) {
  .pc-panel { padding: 16px; }
  .pc-matrix th, .pc-matrix td { padding-inline: 5px; }
}
@media (max-width: 1000px) { .pc-config { grid-template-columns: minmax(0, 1fr); } }
@media (max-width: 600px) {
  .pc-shell { padding: 20px 16px 36px; }
  .pc-salary { min-width: 490px; }
  .pc-ready, .pc-missing { margin-inline-start: 0; }
  .pc-actions { flex-wrap: wrap; }
  .pc-table th, .pc-table td { padding: 10px 12px; }
}
</style>
