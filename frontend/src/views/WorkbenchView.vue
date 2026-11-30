<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button v-if="isCertificate" class="btn primary" data-testid="open-import" type="button" @click="openImport">
          导入{{ meta.entity }}核验
        </button>
        <button v-else class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>
            {{ row.status }}
            <span v-if="isCertificate && row['需补核']" class="tag tag-warn">待补核</span>
          </td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据<template v-if="isCertificate">，可先导入厂商证书</template>
            <template v-else>，可先登记{{ meta.entity }}</template>
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="showImport" class="modal-backdrop" data-testid="import-modal">
      <form class="modal" @submit.prevent="submitImport">
        <h3>导入{{ meta.entity }}核验</h3>
        <p class="page-desc">按证书原文填写，系统同时核对仪器编号、校准项目和签发有效期；同编号补发且偏差值不同会保留旧登记并标记待补核。</p>
        <label v-for="field in importFields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input
            v-model="importValues[field]"
            :data-testid="`import-${field}`"
            :required="importRequired.includes(field)"
            :placeholder="field === '签发日期' || field === '有效期至' ? 'YYYY-MM-DD' : ''"
          />
        </label>
        <div v-if="lastReceipt" class="receipt" :class="lastReceiptOk ? 'receipt-ok' : 'receipt-bad'" data-testid="import-receipt">
          <strong>{{ lastReceiptTitle }}</strong>
          <p v-if="lastReceiptMessage">{{ lastReceiptMessage }}</p>
          <ul v-if="receiptChecks.length">
            <li v-for="(result, name) in receiptChecks" :key="name">{{ name }}核验：{{ result }}</li>
          </ul>
          <ul v-if="receiptWarnings.length">
            <li v-for="(text, index) in receiptWarnings" :key="index">{{ text }}</li>
          </ul>
        </div>
        <div class="page-actions">
          <button class="btn" type="button" @click="showImport = false">关闭</button>
          <button class="btn primary" data-testid="submit-import" type="submit" :disabled="creating">
            {{ creating ? '核验中…' : '提交核验' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="infoMessage" class="info-text">{{ infoMessage }}</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  importCertificate,
  listEntries,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import type { ActionResult, EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const isCertificate = meta.key === 'calibration_certificate'
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const infoMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const showImport = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const importFields = meta.importFields ?? []
// 与后端 CERT_REQUIRED_FIELDS 对齐，签发机构等非三要素字段允许为空。
const importRequired = ['证书编号', '仪器编号', '校准项目', '签发日期', '有效期至', '偏差值']
const importValues = ref<Record<string, string>>({})
const lastReceipt = ref<ActionResult['receipt'] | null>(null)

const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  {
    label: meta.metrics[1],
    value: isCertificate
      ? rows.value.filter((row) => row.status === '可用').length
      : rows.value.filter((row) => row.status === meta.statuses[1]).length,
  },
  {
    label: meta.metrics[2],
    value: isCertificate
      ? rows.value.filter((row) => row.status === '待核').length
      : rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)
const lastReceiptOk = computed(() => lastReceipt.value?.accepted === true)
const lastReceiptTitle = computed(() => {
  const r = lastReceipt.value
  if (!r) return ''
  if (r.duplicate) return '重复证书已拦截'
  return r.accepted ? '导入核验通过' : '导入核验未通过'
})
const lastReceiptMessage = computed(() => String(lastReceipt.value?.message ?? ''))
const receiptChecks = computed(() => lastReceipt.value?.checks ?? {})
const receiptWarnings = computed(() => lastReceipt.value?.warnings ?? [])

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  infoMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    infoMessage.value = result.message
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

function openImport() {
  importValues.value = Object.fromEntries(importFields.map((field) => [field, '']))
  lastReceipt.value = null
  errorMessage.value = ''
  infoMessage.value = ''
  showImport.value = true
}

async function submitImport() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await importCertificate(importValues.value)
    lastReceipt.value = result.receipt ?? null
    if (!result.ok) {
      errorMessage.value = result.message
      return
    }
    infoMessage.value = result.message
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导入失败'
  } finally {
    creating.value = false
  }
}

function describeReceipt(result: ActionResult): string {
  const r = result.receipt
  if (!r) return result.message
  const parts = [result.message]
  if (r.certificate_no) {
    parts.push(`证书号 ${r.certificate_no}${r.version_no ? ` 第${r.version_no}版` : ''}`)
  }
  if (r.recheck_required) parts.push('需补核')
  if (r.superseded_versions?.length) parts.push(`旧版本第${r.superseded_versions.join('、')}版已失效并保留登记`)
  return parts.join('；')
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  infoMessage.value = ''
  try {
    // 标记运行需要指定拟用证书号；留空则后端按仪器编号自动解析当前可用版本。
    let certificateNo: string | undefined
    if (meta.key === 'equipment_deploy' && action === '标记运行') {
      const input = window.prompt('请输入用于启用核验的证书编号（留空则自动匹配本仪器当前可用证书）', String(row['启用证书号'] ?? ''))
      if (input === null) return
      certificateNo = input.trim() || undefined
    }
    const result = await applyAction(meta.key, Number(row.id), action, certificateNo)
    if (!result.ok) throw new Error(result.message)
    infoMessage.value = describeReceipt(result)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>
