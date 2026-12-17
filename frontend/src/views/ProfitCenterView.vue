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

    <div v-loading="configLoading" @dragover.prevent @drop.prevent class="pc-config">
      <template v-if="activeTab === 'templates'">
        <section class="pc-card">
          <div class="pc-card-head"><h3 class="pc-card-title">{{ $platformText('简表模板管理') }}</h3></div>
          <div class="pc-card-body pc-scroll">
            <p class="pc-hint pc-hint--first">
              {{ $platformText('模板一次上传长期保存，每月上报只需传数据源文件，不必重复上传模板') }}
            </p>
            <table class="pc-matrix pc-templates">
              <thead><tr><th>{{ $platformText('利润中心') }}</th><th>{{ $platformText('简表模板') }} (.xlsx)</th><th>{{ $platformText('上传时间') }}</th></tr></thead>
              <tbody><tr v-for="slot in templates" :key="slot.key">
                <th scope="row">{{ slot.label }}</th>
                <td>
                  <ProfitFileSlot saved :label="slot.label" accept=".xlsx" :disabled="templateWorking || running"
                    :file="slot.uploaded ? { name: slot.stored_name || slot.template, size: slot.size } : undefined"
                    @choose="doUploadTemplates([$event], slot.key)" @remove="handleRemoveTemplate(slot.key)" />
                </td>
                <td>{{ slot.uploaded_at || '—' }}</td>
              </tr></tbody>
            </table>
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

        <div v-if="monthTokens" class="pc-side">
          <section class="pc-card pc-panel pc-reports">
            <div class="pc-line">
              <h3>{{ $platformText('报表清单') }}</h3>
              <el-button link type="primary" @click="showRequirements = true">{{ $platformText('文件要求') }}</el-button>
            </div>
            <p class="pc-hint">{{ $platformText('按地区和月份点击或拖入文件，文件名不限。每格一份，点击文件名查看信息。') }}</p>
            <el-dialog v-model="showRequirements" :title="$platformText('文件要求')" width="min(520px, 92vw)" append-to-body>
              <p>{{ $platformText('四地源报表') }} · .xls (BIFF8)</p>
              <p>{{ $platformText('印尼汇总表') }} / {{ $platformText('财务手工比对版') }} · .xlsx / .xlsm</p>
              <p>{{ $platformText('文件归属由上传位置决定，请核对地区和月份。') }}</p>
            </el-dialog>
            <div class="pc-scroll">
              <table class="pc-matrix pc-uploads">
                <thead><tr>
                  <th>{{ $platformText('利润中心') }}</th>
                  <th>{{ $platformText('上月') }} · {{ monthTokens.prevPeriod }}</th>
                  <th>{{ $platformText('本月') }} · {{ monthTokens.period }}</th>
                </tr></thead>
                <tbody><tr v-for="row in reportChecklist" :key="row.label">
                  <th scope="row">{{ row.label }}</th>
                  <td v-for="key in row.keys" :key="key || 'none'">
                    <ProfitFileSlot v-if="key" v-bind="slotProps(key)" @choose="assign(key, $event)" @remove="delete files[key]" />
                    <span v-else>{{ $platformText('无需上传') }}</span>
                  </td>
                </tr></tbody>
              </table>
            </div>
            <p class="pc-hint">{{ $platformText('四地源报表') }} .xls　·　{{ $platformText('印尼汇总表') }} .xlsx / .xlsm</p>
          </section>
          <details class="pc-card pc-panel">
            <summary>{{ $platformText('财务手工比对版') }} · {{ $platformText('选填') }} ({{ referenceCount }} / {{ regions.length }})</summary>
            <table class="pc-matrix">
              <tbody><tr v-for="region in regions" :key="region.key">
                <th scope="row">{{ region.label }}</th>
                <td><ProfitFileSlot v-bind="slotProps('reference:' + region.key)"
                  @choose="assign('reference:' + region.key, $event)" @remove="delete files['reference:' + region.key]" /></td>
              </tr></tbody>
            </table>
          </details>
        </div>

        <div v-if="monthTokens" class="pc-side">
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
                        placeholder="—" :disabled="running" :controls="false" :min="0" />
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
              <strong v-if="monthTokens" role="status">{{ $platformText('必需报表') }} {{ uploadedCount }} / {{ requiredData.size }}</strong>
            </div>
            <el-progress :percentage="requiredData.size ? Math.round(uploadedCount * 100 / requiredData.size) : 0" :show-text="false" />
            <div v-for="group in progressGroups" :key="group.label" class="pc-line">
              <span>{{ group.label }}</span><strong>{{ group.ready }} / {{ group.total }}</strong>
            </div>
            <el-alert v-if="runError" :title="runError" type="error" :closable="false" show-icon />
            <p v-if="invalidKeys.length" class="pc-hint pc-hint--warn">{{ $platformText('校验失败') }} · {{ invalidKeys.map(slotLabel).join('、') }}</p>
            <div class="pc-actions">
              <a v-if="result" href="#profit-report-results" @click.prevent="scrollToSection('profit-report-results')">{{ $platformText('查看校验结果') }}</a>
              <span v-else-if="missingDataFiles.length">{{ $platformText('还缺报表') }} {{ missingDataFiles.length }} {{ missingDataFiles.length <= 2 ? missingDataFiles.join('、') : '' }}</span>
              <span v-else>{{ templatesReady ? $platformText('报表已齐，请核对工资口径后生成') : $platformText('模板未传齐') }}</span>
              <el-button type="primary" :loading="running" :disabled="!canRun" @click="review = true">{{ $platformText('核对并提交') }}</el-button>
            </div>
            <el-dialog v-model="review" :title="$platformText('核对上报文件')" width="min(600px, 92vw)" append-to-body>
              <p>{{ $platformText('文件归属由上传位置决定，请核对地区和月份。') }}</p>
              <div v-for="key in reviewKeys" :key="key" class="pc-review">
                <span>{{ slotLabel(key) }}</span><b>{{ files[key]?.name }}</b>
              </div>
              <template #footer>
                <el-button @click="review = false">{{ $platformText('取消') }}</el-button>
                <el-button type="primary" :disabled="!canRun" @click="handleRun">{{ $platformText('生成结果') }}</el-button>
              </template>
            </el-dialog>
          </section>
        </div>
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

      <section v-if="result.output_audits?.length" class="pc-card pc-panel">
        <h3>{{ $platformText('最终简表复核') }}</h3>
        <div v-for="audit in result.output_audits" :key="audit.region">
          <p class="pc-hint">
            {{ audit.region }} · {{ audit.count }} {{ $platformText('项检查') }}
            <span :class="audit.issues.length ? 'is-bad' : 'is-ok'">
              {{ audit.issues.length ? $platformText('未通过') : $platformText('通过') }}
            </span>
          </p>
          <ul v-if="audit.issues.length" class="pc-notes">
            <li v-for="issue in audit.issues" :key="issue">{{ issue }}</li>
          </ul>
        </div>
      </section>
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
import { CircleCheck, Document, Download, TrendCharts, Upload } from '@element-plus/icons-vue'
import ProfitFileSlot from '../components/ProfitFileSlot.vue'
import { ElMessage } from 'element-plus'
import { platformText } from '../platformLocale'
import { downloadBlob } from '../services/api'
import {
  profitCenterApi,
  type ProfitCenterCheck,
  type ProfitCenterConfig,
  type ProfitCenterRunResult,
  type ProfitCenterTemplateSlot,
} from '../services/profitCenter'

const review = ref(false)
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
const allPassed = computed(() => !!result.value
  && result.value.checks.every(checkPassed)
  && !result.value.output_audits?.some(audit => audit.issues.length))
const filteredDiffs = computed(() => {
  const diffs = result.value?.diffs ?? []
  return diffFilter.value === 'all' ? diffs : diffs.filter(diff => !diff.match)
})

const monthTokens = computed(() => {
  const m = /^(\d{4})-(\d{1,2})$/.exec(month.value.trim())
  if (!m) return null
  const year = Number(m[1])
  const mon = Number(m[2])
  if (mon < 2 || mon > 12) return null
  const pad = (v: number) => String(v).padStart(2, '0')
  return { period: `${year}${pad(mon)}`, prevPeriod: `${year}${pad(mon - 1)}` }
})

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
interface Draft { files: Record<string, File>; salaries: Record<string, ExecSalaryTriple> }
const drafts = new Map<string, Draft>()
const draft = ref<Draft>({ files: {}, salaries: {} })
const files = computed(() => draft.value.files)
const execInputs = computed(() => draft.value.salaries)
const filledCount = computed(() => Object.values(execInputs.value).reduce(
  (sum, triple) => sum + salaryFields.value.filter(field => Number.isFinite(triple[field.key])).length, 0,
))

watch([() => monthTokens.value?.period, execRegions], ([period, offices]) => {
  const current: Draft = (period ? drafts.get(period) : undefined) ?? { files: {}, salaries: {} }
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

function slotLabel(key: string) {
  const region = regions.value.find(item => key === 'reference:' + item.key)
  return requiredData.value.get(key) ?? (region?.label + ' · ' + platformText('财务手工比对版'))
}
function extensions(key: string) {
  return key === 'indonesia' || key.startsWith('reference:') ? '.xlsx,.xlsm' : '.xls'
}
function fileError(key: string, file = files.value[key]) {
  if (!file) return ''
  if (!file.size) return platformText('空文件')
  if (!extensions(key).split(',').some(ext => file.name.toLowerCase().endsWith(ext))) {
    return platformText('需使用') + ' ' + extensions(key).replace(',', ' / ')
  }
  return ''
}
function slotProps(key: string) {
  return { file: files.value[key], error: fileError(key), accept: extensions(key), label: slotLabel(key), disabled: running.value }
}
function assign(key: string, file: File) {
  const error = fileError(key, file)
  if (error && files.value[key] && !fileError(key)) {
    ElMessage.warning(error + ' · ' + platformText('已保留原文件'))
    return
  }
  files.value[key] = file
}
const referenceKeys = computed(() => regions.value.map(r => 'reference:' + r.key))
const referenceCount = computed(() => referenceKeys.value.filter(k => files.value[k] && !fileError(k)).length)
const reviewKeys = computed(() => [...requiredData.value.keys(), ...referenceKeys.value.filter(k => files.value[k])])
const invalidKeys = computed(() => reviewKeys.value.filter(k => fileError(k)))
const missingDataFiles = computed(() => [...requiredData.value].filter(([k]) => !files.value[k]).map(([, label]) => label))
const ready = (key: string) => files.value[key] && !fileError(key)
const uploadedCount = computed(() => [...requiredData.value.keys()].filter(ready).length)
const progressGroups = computed(() => {
  const group = (label: string, keys: string[]) => ({ label, ready: keys.filter(ready).length, total: keys.length })
  return [
    group(platformText('上月源报表'), regions.value.map(r => r.key + ':' + monthTokens.value?.prevPeriod)),
    group(platformText('本月源报表'), regions.value.map(r => r.key + ':' + monthTokens.value?.period)),
    group(platformText('印尼汇总表'), ['indonesia']),
    { label: platformText('简表模板'), ready: templates.value.filter(t => t.uploaded).length, total: regions.value.length },
  ]
})
const canRun = computed(() => !!monthTokens.value && templatesReady.value && !invalidKeys.value.length
  && !missingDataFiles.value.length && !templateWorking.value && !running.value)

function scrollToSection(id: string) {
  const section = document.getElementById(id)
  section?.focus({ preventScroll: true })
  section?.scrollIntoView({ block: 'start' })
}

function formatNumber(value: number) {
  return Number(value ?? 0).toLocaleString('en-US')
}
function checkPassed(check: ProfitCenterCheck) {
  return !check.unverified && check.pass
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

async function doUploadTemplates(list: File[], targetKey: string) {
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
  review.value = false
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
.pc-config { display: grid; grid-template-columns: minmax(0, 1fr) minmax(381px, 32%); gap: 16px 18px; }
.pc-config > .pc-card:not(.pc-reports) { grid-column: 1 / -1; }
.pc-card { background: var(--surface); border: 1px solid var(--border); border-radius: 10px; overflow: hidden; }
.pc-card-head { padding: 16px 22px; border-bottom: 1px solid var(--border); }
.pc-card-head--row { display: flex; align-items: center; justify-content: space-between; gap: 16px; flex-wrap: wrap; }
.pc-card-title { margin: 0; font-size: 15px; font-weight: 650; color: var(--el-text-color-primary); }
.pc-card-body { padding: 22px; }
.pc-notes { margin: 0; font-size: 13px; line-height: 1.9; color: var(--el-text-color-regular); }
.pc-uploads { min-width: 610px; }
.pc-uploads th:first-child { width: 18%; }
.pc-templates { min-width: 540px; }
.pc-templates th:first-child, details th { width: 24%; }
.pc-templates th:last-child { width: 25%; }
.pc-uploads td, .pc-templates td { padding: 9px 6px; }
.pc-uploads thead th:last-child { color: #066acf; }
.pc-review { display:grid; grid-template-columns: 1fr 1fr; gap:12px; padding:8px 0; border-bottom:1px solid var(--border); overflow-wrap:anywhere; }
summary { cursor:pointer; font-weight:600; }
.pc-empty { padding: 8px 0; margin: 0; color: var(--ink-muted); font-size: 13px; }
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
.pc-missing { color: #995006; }
.pc-panel { padding: 20px 22px; }
.pc-panel h3 { color: var(--el-text-color-primary); font-size: 17px; font-weight: 650; margin: 0; }
.pc-line { justify-content: space-between; margin-bottom: 16px; }
.pc-reports .pc-matrix { margin-top: 16px; }
.pc-matrix { width: 100%; border-spacing: 0; table-layout: fixed; text-align: start; }
.pc-matrix th, .pc-matrix td { padding: 4px 12px; height: 49px; text-align: start; overflow-wrap: anywhere; }
.pc-matrix thead th { background: #f5f7fa; font-weight: 550; color: #535e6e; height: 39px; }
.pc-matrix tbody th { font-size: 14px; font-weight: 500; color: var(--el-text-color-primary); }
.pc-matrix tbody tr + tr > * { border-top: 1px solid var(--border); }
.pc-side { display: flex; flex-direction: column; gap: 16px; min-width: 0; }
.pc-scroll { overflow-x: auto; }
.pc-salary thead th:not(:first-child) { text-align: right; }
.pc-salary th { padding-inline: 3px; font-size: 12px; }
.pc-salary tbody th { font-size: 13px; }
.pc-salary thead th:first-child { width: 26%; }
.pc-salary td { padding: 4px 5px; height: 56px; }
.pc-salary .el-input-number { width: 100%; }
.pc-salary :deep(.el-input__inner) { text-align: right; font-variant-numeric: tabular-nums; }
.pc-salary :deep(.el-input__wrapper) { min-height: 36px; padding-inline: 9px; }
.pc-summary { order:-1; display: flex; flex-direction: column; }
.pc-summary .el-progress { margin-bottom: 16px; }
.pc-actions { font-size:13px; color:var(--ink-muted); padding-top: 16px; border-top: 1px solid var(--border); margin: auto 0 0; }
.pc-actions a { color: var(--el-color-primary); }
.pc-actions .el-button { width:100%; margin-top:12px; font-weight: 600; min-height: 38px; }
#profit-report-results { scroll-margin-top: 16px; }
.pc-results { margin-top: 28px; display: flex; flex-direction: column; gap: 20px; }
.pc-result-head { display: flex; align-items: center; justify-content: space-between; gap: 16px; }
.pc-status { font-size: 15px; font-weight: 650; }
.pc-status.is-pass { color: #0066cc; }
.pc-status.is-fail { color: #c0392b; }
.pc-table { width: 100%; border-collapse: collapse; font-size: 13px; }
.pc-table th { padding: 12px 22px; background: #f5f7fa; text-align: left; font-weight: 600; color: #465566; white-space: nowrap; }
.pc-table td { padding: 12px 22px; border-top: 1px solid var(--el-border-color-lighter); color: var(--el-text-color-regular); }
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
@media (max-width: 1090px) { .pc-config { grid-template-columns: minmax(0, 1fr); } }
@media (max-width: 600px) {
  .pc-shell { padding: 20px 16px 36px; }
  .pc-salary { min-width: 334px; }
  .pc-ready, .pc-missing { margin-inline-start: 0; }
  .pc-panel { padding: 12px; }
  .pc-table th, .pc-table td { padding: 10px 12px; }
}
</style>
