<template>
  <section class="page" data-module="screening_copy">
    <header class="page-head">
      <div>
        <h2>可放映送审副本</h2>
        <p class="page-desc">
          许可经办人按展演场次逐段登记放映授权；场务按节目送审号下载可放映副本，
          在展演活动确认实际放映段后核销。未获准片段只列入待续办，不携带存储位置。
        </p>
      </div>
    </header>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">授权有效片段</span>
        <strong class="stat-value">{{ licenseStats.valid }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">待办/撤回授权</span>
        <strong class="stat-value">{{ licenseStats.pending }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">可放映副本</span>
        <strong class="stat-value">{{ copyStats.issuable }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">已核销/已失效</span>
        <strong class="stat-value">{{ copyStats.closed }}</strong>
      </article>
    </div>

    <p v-if="message" :class="['page-foot', messageKind === 'error' ? 'error-text' : '']">{{ message }}</p>

    <!-- 场务按送审号下载（断网重取同一入口） -->
    <section class="screening-panel">
      <h3>场务取送审文件</h3>
      <form class="filter-bar" @submit.prevent="loadDocument">
        <label class="filter-item">
          <span>节目送审号</span>
          <input v-model="downloadForm.reviewNo" data-testid="doc-review-no" placeholder="如 SS-2026-100" required />
        </label>
        <label class="filter-item">
          <span>展演场次</span>
          <input v-model="downloadForm.session" data-testid="doc-session" placeholder="如 周六场" required />
        </label>
        <button class="btn primary" data-testid="doc-fetch" type="submit">按送审号取文件</button>
      </form>
      <div v-if="document" class="doc-box" data-testid="doc-result">
        <p>
          送审号 <strong>{{ document.送审号 }}</strong> · {{ document.展演场次 }} ·
          状态 <span class="status-tag">{{ document.状态 }}</span> ·
          许可版本号 <strong>v{{ document.许可版本号 }}</strong>
        </p>
        <table class="data-table">
          <thead>
            <tr><th>记录影像</th><th>获准影像片段</th><th>存储位置</th><th>许可经办人</th></tr>
          </thead>
          <tbody>
            <tr v-for="clip in document.许可片段" :key="clip.license_id ?? clip.影像片段">
              <td>{{ clip.记录影像 }}</td>
              <td>{{ clip.影像片段 }}</td>
              <td>{{ clip.存储位置 }}</td>
              <td>{{ clip.许可经办人 }}</td>
            </tr>
          </tbody>
        </table>
        <p v-if="document.待续办授权?.length" class="page-desc">
          待续办授权（不含存储位置）：
          <span v-for="clip in document.待续办授权" :key="clip.license_id" class="legend-item">
            {{ clip.影像片段 }}（{{ clip.授权状态 }}）
          </span>
        </p>
      </div>
    </section>

    <!-- 放映授权名单 -->
    <section class="screening-panel">
      <div class="page-head">
        <h3>放映授权名单</h3>
        <div class="page-actions">
          <button class="btn primary" data-testid="open-license" type="button" @click="openLicenseModal">
            登记放映授权
          </button>
        </div>
      </div>
      <div class="table-scroll"><table class="data-table">
        <thead>
          <tr>
            <th>送审号</th><th>展演场次</th><th>记录影像</th><th>影像片段</th>
            <th>存储位置</th><th>许可经办人</th><th>状态</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in licenses" :key="row.id" :data-status="row.status">
            <td>{{ row.送审号 }}</td>
            <td>{{ row.展演场次 }}</td>
            <td>{{ row.记录影像 }}</td>
            <td>{{ row.影像片段 }}</td>
            <td>{{ row.存储位置 }}</td>
            <td>{{ row.许可经办人 }}</td>
            <td><span class="status-tag">{{ row.status }}</span></td>
            <td class="row-actions">
              <button
                v-if="row.status === '待办授权'"
                class="link" type="button"
                :data-testid="`grant-${row.id}`"
                @click="grant(row.id)"
              >授予许可</button>
              <button
                v-if="row.status !== '已撤回'"
                class="link" type="button"
                :data-testid="`revoke-${row.id}`"
                @click="revoke(row.id)"
              >撤回授权</button>
              <span v-else class="page-desc">已撤回</span>
            </td>
          </tr>
          <tr v-if="!licenses.length">
            <td colspan="8" class="empty-state">暂无放映授权，先登记片段授权</td>
          </tr>
        </tbody>
      </table></div>
    </section>

    <!-- 送审副本台账 -->
    <section class="screening-panel">
      <div class="page-head">
        <h3>送审副本台账</h3>
        <div class="page-actions">
          <button class="btn primary" data-testid="open-copy" type="button" @click="openCopyModal">
            建立送审草案
          </button>
        </div>
      </div>
      <div class="table-scroll"><table class="data-table">
        <thead>
          <tr>
            <th>送审号</th><th>展演场次</th><th>记录影像</th><th>展演活动</th>
            <th>状态</th><th>许可版本</th><th>获准/待续办</th><th>失效原因</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in copies" :key="row.id" :data-status="row.status">
            <td>{{ row.送审号 }}</td>
            <td>{{ row.展演场次 }}</td>
            <td>{{ row.记录影像 }}</td>
            <td>{{ row.展演活动 || '—' }}</td>
            <td><span class="status-tag">{{ row.status }}</span></td>
            <td>v{{ row.许可版本号 }}</td>
            <td>{{ row.获准片段数 }} / {{ row.待续办片段数 }}</td>
            <td>{{ row.失效原因 || '—' }}</td>
            <td class="row-actions">
              <button
                v-if="row.status === '送审草案'"
                class="link" type="button"
                :data-testid="`issue-${row.id}`"
                @click="issue(row.id)"
              >送审通过</button>
              <button
                v-if="row.status === '可放映'"
                class="link" type="button"
                :data-testid="`redeem-${row.id}`"
                @click="openRedeemModal(row)"
              >核销副本</button>
              <button
                v-if="row.status !== '送审草案'"
                class="link" type="button"
                :data-testid="`export-${row.id}`"
                @click="exportCsv(row.id)"
              >下载CSV</button>
              <button class="link" type="button" :data-testid="`detail-${row.id}`" @click="showDetail(row)">
                许可名单
              </button>
            </td>
          </tr>
          <tr v-if="!copies.length">
            <td colspan="9" class="empty-state">暂无送审副本，可先建立送审草案</td>
          </tr>
        </tbody>
      </table></div>

      <div v-if="detailCopy" class="doc-box" data-testid="copy-detail">
        <h4>副本 {{ detailCopy.送审号 }} · {{ detailCopy.展演场次 }} 许可名单</h4>
        <p class="page-desc">获准片段（含存储位置，仅供本场放映）：</p>
        <ul class="clip-list">
          <li v-for="clip in detailCopy.获准片段" :key="clip.license_id">
            {{ clip.影像片段 }} — {{ clip.存储位置 }}（{{ clip.许可经办人 }}）
          </li>
        </ul>
        <p class="page-desc">待续办片段（无存储位置）：</p>
        <ul class="clip-list">
          <li v-for="clip in detailCopy.待续办片段" :key="clip.license_id">
            {{ clip.影像片段 }} — {{ clip.授权状态 }}：{{ clip.续办原因 }}
          </li>
          <li v-if="!detailCopy.待续办片段.length" class="empty-state">无</li>
        </ul>
        <p v-if="detailCopy.范围变更记录?.length" class="page-desc">范围变更记录：</p>
        <ul class="clip-list" v-if="detailCopy.范围变更记录?.length">
          <li v-for="(item, idx) in detailCopy.范围变更记录" :key="idx">
            v{{ item.许可版本号 }} · {{ item.变更 }} · {{ item.影像片段 }}（{{ item.说明 }}）
          </li>
        </ul>
      </div>
    </section>

    <!-- 登记授权弹窗 -->
    <div v-if="licenseModal" class="modal-backdrop" data-testid="license-modal">
      <form class="modal" @submit.prevent="submitLicense">
        <h3>登记放映授权</h3>
        <label v-for="field in licenseFields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="licenseForm[field]" :data-testid="`license-form-${field}`" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="licenseModal = false">取消</button>
          <button class="btn primary" data-testid="submit-license" type="submit">确认登记</button>
        </div>
      </form>
    </div>

    <!-- 建立草案弹窗 -->
    <div v-if="copyModal" class="modal-backdrop" data-testid="copy-modal">
      <form class="modal" @submit.prevent="submitCopy">
        <h3>建立送审草案</h3>
        <label v-for="field in copyFields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="copyForm[field]" :data-testid="`copy-form-${field}`" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="copyModal = false">取消</button>
          <button class="btn primary" data-testid="submit-copy" type="submit">确认建档</button>
        </div>
      </form>
    </div>

    <!-- 核销弹窗 -->
    <div v-if="redeemModal" class="modal-backdrop" data-testid="redeem-modal">
      <form class="modal" @submit.prevent="submitRedeem">
        <h3>核销送审副本 {{ redeemTarget?.送审号 }}</h3>
        <label class="create-field">
          <span>展演活动名称（须已执行策划活动）</span>
          <input v-model="redeemForm.展演活动" data-testid="redeem-activity" required />
        </label>
        <label class="create-field">
          <span>场务</span>
          <input v-model="redeemForm.场务" data-testid="redeem-staff" />
        </label>
        <label class="create-field">
          <span>实际放映片段（留空表示放映全部获准片段，多个用逗号分隔）</span>
          <input v-model="redeemForm.clips" data-testid="redeem-clips" :placeholder="allowedClipNames" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="redeemModal = false">取消</button>
          <button class="btn primary" data-testid="submit-redeem" type="submit">确认核销</button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createCopyDraft,
  createLicense,
  downloadCopyCsv,
  fetchScreeningDocument,
  issueCopy,
  listCopies,
  listLicenses,
  redeemCopy,
  runLicenseAction,
} from '@/api/screening-service'
import type { ScreeningCopy, ScreeningLicense } from '@/api/screening-service'

const licenses = ref<ScreeningLicense[]>([])
const copies = ref<ScreeningCopy[]>([])
const message = ref('')
const messageKind = ref<'ok' | 'error'>('ok')

const licenseFields = ['送审号', '展演场次', '记录影像', '影像片段', '存储位置', '许可经办人', '授权依据']
const copyFields = ['送审号', '展演场次', '记录影像', '展演活动', '场务']
const emptyForm = (fields: string[]) => Object.fromEntries(fields.map((field) => [field, '']))

const licenseModal = ref(false)
const licenseForm = ref<Record<string, string>>(emptyForm(licenseFields))
const copyModal = ref(false)
const copyForm = ref<Record<string, string>>(emptyForm(copyFields))

const redeemModal = ref(false)
const redeemTarget = ref<ScreeningCopy | null>(null)
const redeemForm = ref({ 展演活动: '', 场务: '', clips: '' })

const downloadForm = ref({ reviewNo: '', session: '' })
const document = ref<Record<string, any> | null>(null)
const detailCopy = ref<ScreeningCopy | null>(null)

const licenseStats = computed(() => ({
  valid: licenses.value.filter((row) => row.status === '授权有效').length,
  pending: licenses.value.filter((row) => row.status !== '授权有效').length,
}))
const copyStats = computed(() => ({
  issuable: copies.value.filter((row) => row.status === '可放映').length,
  closed: copies.value.filter((row) => ['已核销', '已失效'].includes(row.status)).length,
}))
const allowedClipNames = computed(() =>
  (redeemTarget.value?.获准片段 ?? []).map((clip) => clip.影像片段).join('、'),
)

function notify(text: string, kind: 'ok' | 'error' = 'ok') {
  message.value = text
  messageKind.value = kind
}

async function reload() {
  try {
    const [licenseRows, copyRows] = await Promise.all([listLicenses(), listCopies()])
    licenses.value = licenseRows
    copies.value = copyRows
  } catch (error) {
    notify(error instanceof Error ? error.message : '数据读取失败', 'error')
  }
}

function openLicenseModal() {
  licenseForm.value = emptyForm(licenseFields)
  licenseModal.value = true
}

async function submitLicense() {
  try {
    const result = await createLicense(licenseForm.value)
    if (!result.ok) throw new Error(result.message)
    licenseModal.value = false
    notify('放映授权已登记，状态为待办授权')
    await reload()
  } catch (error) {
    notify(error instanceof Error ? error.message : '登记失败', 'error')
  }
}

async function grant(id: number) {
  try {
    const result = await runLicenseAction(id, '授予许可')
    if (!result.ok) throw new Error(result.message)
    notify('许可已授予')
    await reload()
  } catch (error) {
    notify(error instanceof Error ? error.message : '授权失败', 'error')
  }
}

async function revoke(id: number) {
  try {
    const result = await runLicenseAction(id, '撤回授权')
    if (!result.ok) throw new Error(result.message)
    notify(result.message)
    await reload()
  } catch (error) {
    notify(error instanceof Error ? error.message : '撤回失败', 'error')
  }
}

function openCopyModal() {
  copyForm.value = emptyForm(copyFields)
  copyModal.value = true
}

async function submitCopy() {
  try {
    const result = await createCopyDraft(copyForm.value)
    if (!result.ok) throw new Error(result.message)
    copyModal.value = false
    notify(result.message)
    await reload()
  } catch (error) {
    notify(error instanceof Error ? error.message : '建档失败', 'error')
  }
}

async function issue(id: number) {
  try {
    const result = await issueCopy(id)
    if (!result.ok) throw new Error(result.message)
    notify(result.message)
    await reload()
  } catch (error) {
    notify(error instanceof Error ? error.message : '送审失败', 'error')
  }
}

function openRedeemModal(row: ScreeningCopy) {
  redeemTarget.value = row
  redeemForm.value = { 展演活动: String(row.展演活动 ?? ''), 场务: String(row.场务 ?? ''), clips: '' }
  redeemModal.value = true
}

async function submitRedeem() {
  if (!redeemTarget.value) return
  const clips = redeemForm.value.clips
    .split(/[，,]/)
    .map((item) => item.trim())
    .filter(Boolean)
  try {
    const result = await redeemCopy(redeemTarget.value.id, {
      展演活动: redeemForm.value.展演活动,
      场务: redeemForm.value.场务,
      实际放映片段: clips,
    })
    if (!result.ok) throw new Error(result.message)
    redeemModal.value = false
    notify(result.message)
    await reload()
  } catch (error) {
    notify(error instanceof Error ? error.message : '核销失败', 'error')
  }
}

async function exportCsv(id: number) {
  try {
    await downloadCopyCsv(id)
    notify('送审 CSV 已下载，仅包含本场获准片段')
  } catch (error) {
    notify(error instanceof Error ? error.message : '导出失败', 'error')
  }
}

function showDetail(row: ScreeningCopy) {
  detailCopy.value = row
}

async function loadDocument() {
  document.value = null
  const result = await fetchScreeningDocument(downloadForm.value.reviewNo.trim(), downloadForm.value.session.trim())
  if (!result.ok) {
    const label = result.status === 410 ? '副本已失效' : result.status === 409 ? '副本尚未生效' : '取文件失败'
    notify(`${label}：${result.error}`, 'error')
    return
  }
  document.value = result.document
  notify('已按送审号取到送审文件（断网重取为同一版本范围）')
}

onMounted(reload)
</script>

<style scoped>
.screening-panel {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 14px 16px;
  margin-bottom: 16px;
}
.screening-panel h3 {
  margin: 0 0 10px;
  font-size: 15px;
}
.status-tag {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 999px;
  background: #eef2ff;
  color: #3730a3;
  font-size: 12px;
}
.doc-box {
  margin-top: 12px;
  padding: 12px;
  border: 1px dashed var(--border);
  border-radius: 8px;
  background: #fafbfc;
}
.clip-list {
  margin: 6px 0 12px;
  padding-left: 18px;
  font-size: 13px;
}
</style>
