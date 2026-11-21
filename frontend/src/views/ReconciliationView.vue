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
      <section class="panel inspection-panel" :aria-label="t('inspection')">
        <div class="inspection-header">
          <h2>{{ t('inspection') }}</h2>
          <StatusBadge v-if="!inspectionReport && !isInspecting" tone="neutral" :label="t('waitingUpload')" />
          <StatusBadge v-else-if="isInspecting" tone="warning" :label="t('checking')" />
          <StatusBadge v-else-if="inspectionReport?.valid" tone="success" :label="t('passed')" />
          <StatusBadge v-else tone="danger" :label="t('invalid')" />
        </div>

        <el-skeleton v-if="isInspecting" :rows="3" animated />
        <div v-else-if="!inspectionReport" class="quiet-state" role="status"><el-icon><Checked /></el-icon><p>{{ t('emptyInspection') }}</p></div>
        <div v-else class="inspection-content">
          <div class="ds-metric-row">
            <MetricCard :label="t('recognizeCompanies')" :value="inspectionReport.companyCodes.join(' / ') || '-'" />
            <MetricCard :label="t('detailRows')" :value="inspectionReport.rowCount + ' ' + t('rows')" />
            <MetricCard :label="t('allocationCount')" :value="inspectionReport.allocationCount + ' ' + t('items')" />
          </div>

          <el-alert
            v-if="inspectionReport.valid"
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

          <el-button
            class="analyze-button"
            type="primary"
            size="large"
            :icon="Cpu"
            :loading="isAnalyzing"
            :disabled="!canAnalyze"
            @click="handleAnalyze"
          >
            {{ t('startAnalysis') }}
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

      <section class="panel status-panel" :aria-label="`${t('process')} / ${t('analysisResult')}`">
        <div class="status-column">
          <h2>{{ t('process') }}</h2>
          <el-steps :active="activeStep" finish-status="success" align-center>
            <el-step v-for="step in displaySteps" :key="step" :title="step" />
          </el-steps>
        </div>

        <div class="result-column">
          <h2>{{ outputMode === 'marked' ? t('markedResult') : t('analysisResult') }}</h2>
          <div v-if="!result" class="quiet-state result-empty" role="status"><el-icon><Document /></el-icon><p>{{ resultEmptyText }}</p></div>
          <div v-else class="result-box">
            <div class="result-title">{{ t('analysisDone') }}</div>
            <div class="ds-metric-row ds-result-metrics">
              <MetricCard :label="t('processedDetails')" :value="result.total + ' ' + t('rows')" />
              <MetricCard :label="t('matchSuccess')" :value="result.matchedAllocations + ' ' + t('allocationRows') + ' ' + result.matched + ' ' + t('rows')" />
              <MetricCard :label="t('exactMatch')" :value="result.exactAllocations + ' ' + t('items')" />
              <MetricCard :label="t('toleranceMatch')" :value="result.toleranceAllocations + ' ' + t('items')" />
              <MetricCard :label="t('amountDifference')" tone="danger" :value="result.differenceAllocations + ' ' + t('allocationRows') + ' ' + result.differences + ' ' + t('rows')" />
              <MetricCard :label="t('unmatched')" tone="warning" :value="result.unmatchedAllocations + ' ' + t('allocationRows') + ' ' + result.unmatched + ' ' + t('rows')" />
            </div>
            <el-button type="primary" plain :icon="Download" @click="downloadResult">
              {{ outputMode === 'marked' ? t('downloadMarked') : t('downloadDetailed') }}
            </el-button>
          </div>
        </div>
      </section>
    </section>
  </main>
  </el-config-provider>
</template>

<script setup lang="ts">
import StatusBadge from '../components/StatusBadge.vue'
import MetricCard from '../components/MetricCard.vue'
import ModuleTitle from '../components/ModuleTitle.vue'
import { computed, ref, watch } from 'vue'
import { Brush, Checked, Cpu, DataAnalysis, Document, Download, QuestionFilled } from '@element-plus/icons-vue'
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
const result = ref<AnalyzeSummary | null>(null)
const inspectionReport = ref<InspectReport | null>(null)

watch(language, () => {
  if (workbook.value && !isAnalyzing.value) void inspectWorkbook()
})

const pendingSteps = computed(() => ['pendingExcel', 'pendingCheck', 'pendingAnalysis', 'pendingGenerate', 'downloadable'].map(t))
const readySteps = computed(() => ['excelUploaded', 'passed', 'pendingAnalysis', 'pendingGenerate', 'downloadable'].map(t))
const analyzingSteps = computed(() => ['readingExcel', 'validatingFields', 'matchingData', 'generating', 'completed'].map(t))
const invalidSteps = computed(() => ['excelUploaded', 'checkFailed', 'fixAccording', 'reupload', 'downloadable'].map(t))
const displaySteps = computed(() => {
  if (isAnalyzing.value || result.value) return analyzingSteps.value
  if (!workbook.value) return pendingSteps.value
  if (inspectionReport.value?.valid) return readySteps.value
  if (inspectionReport.value && !inspectionReport.value.valid) return invalidSteps.value
  return [t('excelUploaded'), t('checkingTable'), t('pendingAnalysis'), t('pendingGenerate'), t('downloadable')]
})
const resultEmptyText = computed(() => {
  if (!workbook.value) return t('noWorkbook')
  if (isInspecting.value) return t('checkingContent')
  if (inspectionReport.value && !inspectionReport.value.valid) return t('invalidAdvice')
  if (inspectionReport.value?.valid) return t('readyAdvice')
  return t('uploadAutoCheck')
})
const canAnalyze = computed(() =>
  workbook.value
  && inspectionReport.value?.valid
  && matchField.value
  && amountField.value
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
  result.value = null
  errorMessage.value = ''
  activeStep.value = 0
}

async function handleFileSelected(file: File) {
  workbook.value = file
  inspectionReport.value = null
  result.value = null
  errorMessage.value = ''
  activeStep.value = 0
  await inspectWorkbook()
}

async function inspectWorkbook() {
  if (!workbook.value) return
  const currentFile = workbook.value
  const currentLocale = language.value
  inspectionReport.value = null
  isInspecting.value = true
  try {
    const report = await inspectCombinedExcel(currentFile, matchField.value, amountField.value, currentLocale)
    if (workbook.value === currentFile && language.value === currentLocale) inspectionReport.value = report
  } catch {
    if (workbook.value !== currentFile || language.value !== currentLocale) return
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
    if (workbook.value === currentFile && language.value === currentLocale) isInspecting.value = false
  }
}

async function handleAnalyze() {
  if (!workbook.value) return
  const currentFile = workbook.value
  const currentMode = outputMode.value
  errorMessage.value = ''
  result.value = null
  isAnalyzing.value = true
  activeStep.value = 1

  const timer = window.setInterval(() => {
    if (activeStep.value < 4) activeStep.value += 1
  }, 450)

  try {
    const analyzed = await analyzeCombinedExcel(currentFile, matchField.value, amountField.value, tolerance.value, currentMode, language.value)
    if (workbook.value !== currentFile || outputMode.value !== currentMode) return
    result.value = analyzed
    activeStep.value = 5
    ElMessage.success(t('analysisDone'))
  } catch (error: any) {
    if (workbook.value !== currentFile || outputMode.value !== currentMode) return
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
.mode-description { margin: -8px 0 24px; color: var(--el-text-color-secondary); font-size: 14px; line-height: 1.6; }
.ds-scope .layout-grid { gap: var(--ds-sp-6); }
.ds-scope .panel { border-radius: var(--ds-radius-card); box-shadow: var(--ds-shadow-1); }

.ds-scope .inspection-header, .ds-scope .section-title-row { min-height: var(--ds-control-h); margin-bottom: var(--ds-sp-4); }
.ds-result-metrics { grid-template-columns: repeat(3, minmax(0, 1fr)); gap: var(--ds-sp-3); margin-bottom: var(--ds-sp-5); }
.ds-result-metrics :deep(.ds-metric) { padding: var(--ds-sp-3); }
.ds-result-metrics :deep(.ds-metric__value) { font-size: 20px; }
.ds-scope .status-panel { padding-top: var(--ds-sp-6); margin-top: var(--ds-sp-8); }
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
.ds-scope .status-panel { margin-top: 24px; padding-top: 24px; }
.ds-scope .quiet-state.result-empty { margin-top: 8px; }
</style>
