<template>
  <el-config-provider :locale="elementLocale">
  <main class="app-shell">
    <section class="workspace ds-scope" aria-labelledby="page-title">
      <header class="module-header">
        <nav class="function-nav" :aria-label="t('menuLabel')">
          <el-menu :default-active="outputMode" mode="horizontal" @select="handleMenuSelect">
            <el-menu-item index="detailed" :disabled="isAnalyzing"><el-icon><Document /></el-icon>{{ t('detailedMode') }}</el-menu-item>
            <el-menu-item index="marked" :disabled="isAnalyzing"><el-icon><Brush /></el-icon>{{ t('markedMode') }}</el-menu-item>
          </el-menu>
        </nav>
        <div class="module-header-end">
          <ModuleTitle class="compact-module-title" :icon="DataAnalysis" title-id="page-title">{{ t('moduleTitle') }}</ModuleTitle>
          <div v-if="standaloneExcel" class="header-actions">
            <el-select
              v-model="language"
              class="language-select"
              :aria-label="t('languageLabel')"
              :disabled="isAnalyzing"
            >
              <el-option v-for="option in localeOptions" :key="option.value" :label="option.label" :value="option.value" />
            </el-select>
          </div>
        </div>
      </header>
      <p class="mode-description" aria-live="polite">{{ t(outputMode === 'marked' ? 'markedModeHelp' : 'detailedModeHelp') }}</p>

      <div class="layout-grid">
        <div class="work-column">
          <section class="panel upload-panel single-upload" :aria-label="t('uploadLabel')">
            <FileDrop
              :title="t('workbookTitle')"
              :file="workbook"
              :disabled="isAnalyzing"
              :company-code="companyCodeText"
              :checking="isInspecting"
              :checking-text="t('dropStatusChecking')"
              :replace-text="t('replaceFile')"
              :uploaded-text="t('uploaded')"
              :pending-text="t('pendingUpload')"
              :upload-prompt="t('uploadPrompt')"
              :supported-text="t('supportedFiles')"
              :filename-label="t('filename')"
              :not-selected-text="t('notSelected')"
              :company-code-label="t('companyCode')"
              :identify-after-text="t('identifyAfter')"
              @selected="handleFileSelected"
            />
          </section>
          <section v-if="result" class="panel result-column" aria-live="polite">
            <div class="result-head">
              <h2>{{ outputMode === 'marked' ? t('markedResult') : t('analysisResult') }}</h2>
              <el-button type="primary" :icon="Download" @click="downloadResult">
                {{ outputMode === 'marked' ? t('downloadMarked') : t('downloadDetailed') }}
              </el-button>
            </div>
            <div class="ds-metric-row ds-result-metrics">
              <MetricCard :label="t('processedDetails')" :value="result.total + ' ' + t('rows')" />
              <MetricCard :label="t('matchSuccess')" :value="result.matchedAllocations + ' ' + t('allocationRows') + ' ' + result.matched + ' ' + t('rows')" />
              <MetricCard :label="t('exactMatch')" :value="result.exactAllocations + ' ' + t('items')" />
              <MetricCard :label="t('toleranceMatch')" :value="result.toleranceAllocations + ' ' + t('items')" />
              <MetricCard :label="t('amountDifference')" tone="danger" :value="result.differenceAllocations + ' ' + t('allocationRows') + ' ' + result.differences + ' ' + t('rows')" />
              <MetricCard :label="t('unmatched')" tone="warning" :value="result.unmatchedAllocations + ' ' + t('allocationRows') + ' ' + result.unmatched + ' ' + t('rows')" />
            </div>
            <p class="result-context">{{ t('companyCode') }} · {{ companyCodeText }}</p>
            <el-alert v-for="item in inspectionReport?.warnings" :key="item" class="message" type="warning" :title="item" :closable="false" show-icon />
          </section>
          <section v-else-if="isAnalyzing" class="panel status-column" role="status">
            <h2>{{ t('process') }}</h2>
            <el-steps :active="activeStep" finish-status="success" align-center>
              <el-step v-for="step in analyzingSteps" :key="step" :title="step" />
            </el-steps>
          </section>
          <section v-else-if="workbook" class="panel inspection-panel" :aria-label="t('inspection')">
            <div class="inspection-header">
              <h2>{{ t('inspection') }}</h2>
              <StatusBadge v-if="!inspectionReport && !isInspecting" tone="warning" :label="t('fieldsRequired')" />
              <StatusBadge v-else-if="isInspecting" tone="warning" :label="t('checking')" />
              <StatusBadge v-else-if="inspectionReport?.valid" tone="success" :label="t('passed')" />
              <StatusBadge v-else tone="danger" :label="t('invalid')" />
            </div>

            <el-skeleton v-if="isInspecting" :rows="3" animated />
            <div v-else-if="inspectionReport" class="inspection-content">
              <div class="ds-metric-row">
                <MetricCard :label="t('recognizeCompanies')" :value="inspectionReport.companyCodes.join(' / ') || '-'" />
                <MetricCard :label="t('detailRows')" :value="inspectionReport.rowCount + ' ' + t('rows')" />
                <MetricCard :label="t('allocationCount')" :value="inspectionReport.allocationCount + ' ' + t('items')" />
              </div>

              <el-alert
                v-if="inspectionReport.valid && !rulesChanged"
                type="success"
                :title="t('inspectionPassed')"
                :closable="false"
                show-icon
              />

              <el-alert
                v-for="item in inspectionReport.errors"
                :key="item"
                class="message"
                type="error"
                :title="item"
                :closable="false"
                show-icon
              />

              <el-alert
                v-for="item in inspectionReport.warnings"
                :key="item"
                class="message"
                type="warning"
                :title="item"
                :closable="false"
                show-icon
              />
            </div>
          </section>
        </div>
        <aside class="panel settings-panel" :aria-label="t('matchingRules')">
          <div class="section-title-row">
            <h2>{{ t('matchingRules') }}</h2>
            <el-popover placement="left" trigger="click" width="300">
              <template #reference>
                <el-button
                  class="help-button"
                  circle
                  text
                  :icon="QuestionFilled"
                  :aria-label="t('ruleHelp')"
                />
              </template>
              <div class="help-content">
                <h3>{{ t('helpTitle') }}</h3>
                <p>{{ t('helpMatch') }}</p>
                <p>{{ t('helpAmount') }}</p>
                <p>{{ t('helpTolerance') }}</p>
              </div>
            </el-popover>
          </div>
          <el-form label-position="top">
            <el-form-item :label="t('matchField')">
              <el-input v-model="matchField" name="match-field" :aria-label="t('matchField')" :disabled="isAnalyzing" clearable />
            </el-form-item>
            <el-form-item :label="t('amountField')">
              <el-input v-model="amountField" name="amount-field" :aria-label="t('amountField')" :disabled="isAnalyzing" clearable />
            </el-form-item>
            <el-form-item :label="t('tolerance')">
              <el-input-number v-model="tolerance" name="tolerance" :aria-label="t('tolerance')" :disabled="isAnalyzing" :min="0" :precision="2" :step="100" controls-position="right" />
            </el-form-item>
          </el-form>

          <el-alert v-if="rulesChanged && !result" :title="t('rulesChanged')" type="info" :closable="false" show-icon />
          <el-button
            class="analyze-button"
            :plain="!!result"
            type="primary"
            size="large"
            :icon="Cpu"
            :loading="isAnalyzing"
            :disabled="!canAnalyze"
            @click="handleAnalyze"
          >
            {{ t(result ? 'reanalyze' : 'startAnalysis') }}
          </el-button>

          <details class="standard-box">
            <summary>{{ t('formatRequirements') }}</summary>
            <ul>
              <li>{{ t('requiredFields') }}</li>
              <li>{{ t('twoCompanies') }}</li>
              <li>{{ t('numericAmount') }}</li>
              <li>{{ t('blankAllocation') }}</li>
            </ul>
          </details>

          <el-alert
            v-if="errorMessage"
            class="message"
            type="error"
            :title="errorMessage"
            :closable="false"
            show-icon
          />
        </aside>
      </div>

    </section>
  </main>
  </el-config-provider>
</template>

<script setup lang="ts">
import StatusBadge from '../components/StatusBadge.vue'
import MetricCard from '../components/MetricCard.vue'
import ModuleTitle from '../components/ModuleTitle.vue'
import { computed, ref, shallowRef, watch } from 'vue'
import { Brush, Cpu, DataAnalysis, Document, Download, QuestionFilled } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import en from 'element-plus/es/locale/lang/en'
import id from 'element-plus/es/locale/lang/id'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import FileDrop from '../components/FileDrop.vue'
import {
  analyzeCombinedExcel,
  downloadBlob,
  inspectCombinedExcel,
  type AnalyzeSummary,
  type InspectReport,
} from '../services/api'
import { platformLanguage } from '../platformLocale'
import { localeOptions, translate, type Locale } from '../i18n'

const supportedLocales: Locale[] = ['zh-CN', 'en', 'id']
const standaloneExcel = import.meta.env.VITE_EDITION === 'excel'
const storedLocale = localStorage.getItem('finance-reconcile-locale') as Locale | null
const language = ref<Locale>(import.meta.env.VITE_EDITION === 'excel' && storedLocale && supportedLocales.includes(storedLocale) ? storedLocale : platformLanguage.value)
watch(platformLanguage, value => { language.value = value })
const elementLocale = computed(() => ({ 'zh-CN': zhCn, en, id }[language.value]))
const t = (key: string) => translate(language.value, key)

watch(language, (locale) => {
  localStorage.setItem('finance-reconcile-locale', locale)
  if (import.meta.env.VITE_EDITION === 'excel') document.documentElement.lang = locale === 'zh-CN' ? 'zh-CN' : locale
  else if (locale !== 'id' && platformLanguage.value !== locale) { localStorage.setItem('finance-platform-language', locale); window.dispatchEvent(new Event('platform-language-change')) }
}, { immediate: true })

const workbook = ref<File | null>(null)
const matchField = ref('分配')
const amountField = ref('原币金额')
const tolerance = ref(100)
const outputMode = ref<'detailed' | 'marked'>('detailed')
const isAnalyzing = ref(false)
const isInspecting = ref(false)
const errorMessage = ref('')
const activeStep = ref(0)
type OutputMode = typeof outputMode.value
const results = shallowRef<Partial<Record<OutputMode, AnalyzeSummary>>>({})
const result = computed(() => results.value[outputMode.value])
const rulesChanged = ref(false)
const inspectionReport = ref<InspectReport | null>(null)
let inspectionVersion = 0

watch([matchField, amountField, tolerance, language], () => {
  if (Object.keys(results.value).length) rulesChanged.value = true
  results.value = {}
  errorMessage.value = ''
})

// Only column changes require another workbook read. Discard late checks even
// if the user edits a column name and then restores its original value.
watch([workbook, matchField, amountField, language], ([file], previous, onCleanup) => {
  const version = ++inspectionVersion
  inspectionReport.value = null
  isInspecting.value = !!file && !!matchField.value.trim() && !!amountField.value.trim()
  if (!isInspecting.value) return
  const timer = window.setTimeout(() => void inspectWorkbook(version), file === previous[0] ? 300 : 0)
  onCleanup(() => window.clearTimeout(timer))
})

const analyzingSteps = computed(() => ['readingExcel', 'validatingFields', 'matchingData', 'generating', 'completed'].map(t))
const canAnalyze = computed(() =>
  workbook.value
  && inspectionReport.value?.valid
  && matchField.value.trim()
  && amountField.value.trim()
  && Number.isFinite(tolerance.value)
  && tolerance.value >= 0
  && !isAnalyzing.value
  && !isInspecting.value,
)
const companyCodeText = computed(() => {
  if (inspectionReport.value?.companyCodes.length) return inspectionReport.value.companyCodes.join(' / ')
  if (result.value) return `${result.value.companyA} / ${result.value.companyB}`
  return undefined
})

function handleMenuSelect(index: string) {
  if (index !== 'detailed' && index !== 'marked') return
  outputMode.value = index
  errorMessage.value = ''
}

function handleFileSelected(file: File) {
  if (isAnalyzing.value) return
  workbook.value = file
  results.value = {}
  rulesChanged.value = false
  errorMessage.value = ''
}

async function inspectWorkbook(version: number) {
  if (!workbook.value) return
  try {
    const report = await inspectCombinedExcel(workbook.value, matchField.value, amountField.value, language.value)
    if (version === inspectionVersion) inspectionReport.value = report
  } catch {
    if (version !== inspectionVersion) return
    inspectionReport.value = {
      valid: false,
      errors: [t('inspectionFailed')],
      warnings: [],
      companyCodes: [],
      rowCount: 0,
      allocationCount: 0,
      requiredColumns: ['公司代码or伙伴公司', '分配', '原币金额'],
    }
  } finally {
    if (version === inspectionVersion) isInspecting.value = false
  }
}

async function handleAnalyze() {
  if (!workbook.value || !canAnalyze.value) return
  const currentFile = workbook.value
  const currentMode = outputMode.value
  errorMessage.value = ''
  const version = inspectionVersion
  const remaining = { ...results.value }
  delete remaining[currentMode]
  results.value = remaining
  isAnalyzing.value = true
  activeStep.value = 1

  const timer = window.setInterval(() => {
    if (activeStep.value < 4) activeStep.value += 1
  }, 450)

  try {
    const analyzed = await analyzeCombinedExcel(currentFile, matchField.value, amountField.value, tolerance.value, currentMode, language.value)
    if (inspectionVersion !== version || outputMode.value !== currentMode) return
    results.value = { ...results.value, [currentMode]: analyzed }
    rulesChanged.value = false
    activeStep.value = 5
    ElMessage.success(t('analysisDone'))
  } catch (error: any) {
    if (inspectionVersion !== version || outputMode.value !== currentMode) return
    activeStep.value = 0
    const detail = error?.response?.data instanceof Blob
      ? await error.response.data.text()
      : error?.response?.data?.detail
    errorMessage.value = parseError(detail)
  } finally {
    window.clearInterval(timer)
    isAnalyzing.value = false
  }
}

function parseError(detail: string | undefined) {
  if (!detail) return t('analysisFailed')
  try {
    const parsed = JSON.parse(detail)
    return parsed.detail ?? t('analysisFailed')
  } catch {
    return t('analysisFailed')
  }
}

function downloadResult() {
  if (!result.value) return
  downloadBlob(result.value.blob, result.value.filename)
}
</script>

<style scoped>
.app-shell { min-height: auto; }
.mode-description { margin: -8px 0 24px; color: var(--el-text-color-secondary); font-size: 14px; line-height: 1.6; }
.ds-scope .layout-grid { gap: var(--ds-sp-6); }
.ds-scope .panel { border-radius: var(--ds-radius-card); box-shadow: var(--ds-shadow-1); }

.ds-scope .inspection-header, .ds-scope .section-title-row { min-height: var(--ds-control-h); margin-bottom: var(--ds-sp-4); }
.ds-result-metrics { grid-template-columns: repeat(3, minmax(0, 1fr)); gap: var(--ds-sp-3); margin-bottom: var(--ds-sp-5); }
.ds-result-metrics :deep(.ds-metric) { padding: var(--ds-sp-3); }
.ds-result-metrics :deep(.ds-metric__value) { font-size: 20px; }
.ds-scope .status-column, .ds-scope .result-column {
  margin-top: 16px; padding: 20px; background: var(--surface); border: 1px solid var(--border);
}
.ds-scope .status-column h2 { margin-bottom: 18px; }
.result-head { display:flex; align-items:center; justify-content:space-between; gap:12px; flex-wrap:wrap; margin-bottom:16px; }
.result-context { margin:0; font-size:13px; color:var(--ds-muted); }
.settings-panel .el-alert { margin-bottom:12px; }
.work-column :deep(.file-card:has(.has-file)) { padding:16px 20px; gap:12px; }
.ds-scope .status-column .el-steps { padding-bottom: var(--ds-sp-6); }
@media (max-width: 760px) { .ds-result-metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 420px) { .ds-result-metrics { grid-template-columns: 1fr; } }

/* v4 - 1:1 redesign: section headings get one consistent accent + rule */
.ds-scope .inspection-header h2,
.ds-scope .section-title-row h2,
.ds-scope .status-column h2,
.ds-scope .result-column h2 {
  display: flex; align-items: center; gap: 9px; margin: 0;
  color: var(--ds-text); font-size: 16px; font-weight: 650;
}
.ds-scope .inspection-header h2::before,
.ds-scope .section-title-row h2::before,
.ds-scope .status-column h2::before,
.ds-scope .result-column h2::before {
  content: ""; flex: 0 0 4px; width: 4px; height: 16px;
  border-radius: 2px; background: var(--ds-primary);
}
.ds-scope .section-title-row { padding-bottom: 14px; border-bottom: 1px solid var(--ds-border); }

</style>
