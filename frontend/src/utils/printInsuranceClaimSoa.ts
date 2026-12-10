import {
  BILLING_PRINT_LETTERHEAD_STYLES,
  buildBillingPrintLetterhead,
  letterHeadBlocks,
} from './billingPrintLetterhead'
import { currencyFractionDigits } from './currencyFormat'
import { fetchInsuranceClaimDetail, type InsuranceClaimDetail } from '../services/common'
import { fetchCostCenterLetterHead, type LetterHeadHtml } from '../services/serviceOrders'

/**
 * Insurance Claim statement printed from the UI, laid out like the IP / OP
 * Statement of Account (same maroon / navy palette, letter head + info grid +
 * service table + totals + note / footer).
 */

const SOA_MAROON = '#800000'
const SOA_NAVY = '#000080'

const NA = '—'

/** Claim line service types in the order used by the Insurance Claim Item doctype. */
const SERVICE_TYPE_ORDER = ['OP', 'IP', 'Lab', 'Pharmacy', 'Other']

const escapeHtml = (value: unknown): string =>
  String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')

function fmtAmount(value: number | null | undefined, currency: string): string {
  const digits = currencyFractionDigits(currency)
  const amount = Number(value || 0)
  if (!Number.isFinite(amount)) return ''
  return amount.toLocaleString('en-US', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })
}

function fmtDate(value: string | null | undefined): string {
  if (!value) return ''
  const raw = String(value).slice(0, 10)
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(raw)
  if (match) return `${match[3]}/${match[2]}/${match[1]}`
  const parsed = new Date(value)
  return Number.isNaN(parsed.getTime()) ? String(value) : parsed.toLocaleDateString('en-GB')
}

function infoCell(label: string, value: string | null | undefined): string {
  const text = String(value ?? '').trim()
  return `<td class="soa-lbl">${escapeHtml(label)}</td><td class="soa-val">${
    text ? escapeHtml(text) : NA
  }</td>`
}

type ClaimItems = InsuranceClaimDetail['claim_items']

/** Group claim lines by Service Type, keeping the doctype option order. */
function groupClaimItems(items: ClaimItems): Array<[string, ClaimItems]> {
  const groups = new Map<string, ClaimItems>()
  for (const row of items || []) {
    const key = String(row.service_type || 'Other').trim() || 'Other'
    const bucket = groups.get(key)
    if (bucket) bucket.push(row)
    else groups.set(key, [row])
  }
  const keys = Array.from(groups.keys())
  const ordered = [
    ...SERVICE_TYPE_ORDER.filter((key) => keys.includes(key)),
    ...keys.filter((key) => !SERVICE_TYPE_ORDER.includes(key)),
  ]
  return ordered.map((key) => [key, groups.get(key) || []] as [string, ClaimItems])
}

function claimItemsRows(items: ClaimItems, currency: string): string {
  const groups = groupClaimItems(items)
  if (!groups.length) {
    return `<tr><td colspan="8" style="text-align:center">No claim items recorded.</td></tr>`
  }
  return groups
    .map(([category, rows]) =>
      rows
        .map((row, index) => {
          const code = String(row.sales_invoice_item || '').trim()
          const itemName = String(row.item_name || '').trim()
          const description = String(row.description || '').trim()
          const nameCell = `${escapeHtml(itemName || code || NA)}${
            description && description !== itemName
              ? `<div class="soa-desc">${escapeHtml(description)}</div>`
              : ''
          }`
          const categoryCell =
            index === 0
              ? `<td class="soa-cat" rowspan="${rows.length}">${escapeHtml(category)}</td>`
              : ''
          return `<tr>${categoryCell}<td>${code ? escapeHtml(code) : NA}</td><td>${nameCell}</td><td class="num">${fmtAmount(
            row.gross_amount,
            currency,
          )}</td><td class="num">${fmtAmount(row.covered_amount, currency)}</td><td class="num">${fmtAmount(
            row.co_pay_amount,
            currency,
          )}</td><td class="num">${fmtAmount(
            row.non_covered_amount,
            currency,
          )}</td><td class="num">${fmtAmount(row.patient_liability, currency)}</td></tr>`
        })
        .join(''),
    )
    .join('')
}

export interface InsuranceClaimSoaOptions {
  currency?: string
  letterHead?: LetterHeadHtml | null
}

/** Build the body HTML for the Insurance Claim statement (SOA look). */
export function buildInsuranceClaimSoaHtml(
  claim: InsuranceClaimDetail,
  opts: InsuranceClaimSoaOptions = {},
): string {
  const currency = (opts.currency || '').toUpperCase()
  const amountLabel = currency ? ` (${currency})` : ''
  const items = claim.claim_items || []

  const invoices =
    claim.sales_invoices && claim.sales_invoices.length
      ? claim.sales_invoices
      : claim.sales_invoice
        ? [claim.sales_invoice]
        : []

  const grossTotal = items.reduce((sum, row) => sum + Number(row.gross_amount || 0), 0)
  const liabilityTotal = items.reduce((sum, row) => sum + Number(row.patient_liability || 0), 0)
  const claimed = Number(claim.total_claimed || 0) || grossTotal
  const approved = Number(claim.total_approved || 0)
  const rejected = Number(claim.total_rejected || 0)
  const balance = Math.max(0, claimed - approved)

  const claimDate = fmtDate(claim.claim_date)
  const meta = `Claim No. ${claim.name}${claimDate ? ` · Claim Date ${claimDate}` : ''}${
    claim.ip_op_source ? ` · ${claim.ip_op_source}` : ''
  }`

  let html = buildBillingPrintLetterhead('Insurance Claim Statement', meta, opts.letterHead)

  html += `<table class="soa-info"><colgroup>
      <col class="soa-c-lb"/><col class="soa-c-vl"/><col class="soa-c-lb"/><col class="soa-c-vl"/>
    </colgroup><tbody>
      <tr>${infoCell('Claim No.', claim.name)}${infoCell('Claim Date', claimDate)}</tr>
      <tr>${infoCell('Patient File No.', claim.patient)}${infoCell(
        'Patient Name',
        claim.patient_name,
      )}</tr>
      <tr>${infoCell('Insurance Company', claim.insurance_payor)}${infoCell(
        'Health Insurance',
        claim.health_insurance,
      )}</tr>
      <tr>${infoCell('Authorization No.', claim.authorization_no)}${infoCell(
        'IP / OP',
        claim.ip_op_source,
      )}</tr>
      <tr>${infoCell('Sales Invoice', invoices.join(', '))}${infoCell(
        'Claim Status',
        claim.status,
      )}</tr>
      <tr>${infoCell('Patient Category', claim.patient_category)}${infoCell(
        'Case No.',
        claim.reference_name,
      )}</tr>
    </tbody></table>`

  html += `<h3 class="soa-h3">Service Details</h3>`
  html += `<table class="data"><colgroup>
      <col class="soa-c-cat"/><col class="soa-c-code"/><col class="soa-c-name"/>
      <col class="soa-c-amt"/><col class="soa-c-amt"/><col class="soa-c-amt"/>
      <col class="soa-c-amt"/><col class="soa-c-amt"/>
    </colgroup><thead><tr>
      <th>Service Category</th><th>Service Code</th><th>Service Name</th>
      <th class="num">Gross${amountLabel}</th><th class="num">Covered${amountLabel}</th>
      <th class="num">Co-pay${amountLabel}</th><th class="num">Non-covered${amountLabel}</th>
      <th class="num">Patient Liability${amountLabel}</th>
    </tr></thead><tbody>${claimItemsRows(items, currency)}
      <tr class="total"><td colspan="7">Total Amount${amountLabel}</td><td class="num">${fmtAmount(
        grossTotal,
        currency,
      )}</td></tr>
    </tbody></table>`

  html += `<h3 class="soa-h3">Claim Summary</h3>`
  html += `<table class="data soa-pay"><colgroup>
      <col style="width:70%"/><col style="width:30%"/>
    </colgroup><thead><tr><th>Description</th><th class="num">Amount${amountLabel}</th></tr></thead>
    <tbody>
      <tr><td>Total Claimed</td><td class="num">${fmtAmount(claimed, currency)}</td></tr>
      <tr><td>Total Approved</td><td class="num">${fmtAmount(approved, currency)}</td></tr>
      <tr><td>Total Rejected</td><td class="num">${fmtAmount(rejected, currency)}</td></tr>
      <tr><td>Total Patient Liability</td><td class="num">${fmtAmount(
        liabilityTotal,
        currency,
      )}</td></tr>
      <tr class="total"><td>Balance Amount</td><td class="num soa-bal">${fmtAmount(
        balance,
        currency,
      )}</td></tr>
    </tbody></table>`

  if (claim.remark) {
    html += `<div class="soa-remark"><b>Remark:</b> ${escapeHtml(claim.remark)}</div>`
  }

  html += `<p class="soa-note">This is a system generated insurance claim statement; it is not a tax invoice.</p>`
  html += letterHeadBlocks(opts.letterHead).footer
  return html
}

const INSURANCE_CLAIM_SOA_STYLES = `
  ${BILLING_PRINT_LETTERHEAD_STYLES}
  body { margin: 0; padding: 16px 20px; font-size: 11px; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
  .lh-title h1 { text-decoration: underline; }
  .soa-info { width: 100%; border-collapse: collapse; margin: 6px 0 10px; table-layout: fixed; }
  .soa-info td { border: 1px solid #000; padding: 4px 6px; vertical-align: top; word-wrap: break-word; font-size: 11px; }
  .soa-lbl { font-weight: 700; color: ${SOA_MAROON}; }
  .soa-val { color: #000; }
  .soa-c-lb { width: 17%; }
  .soa-c-vl { width: 33%; }
  .soa-h3 { margin: 12px 0 4px; font-size: 13px; color: ${SOA_MAROON}; font-weight: 700; text-align: center; }
  table.data { width: 100%; border-collapse: collapse; margin-top: 6px; }
  table.data th { background: #e8eaf0; color: ${SOA_NAVY}; border: 1px solid #000; padding: 4px 5px; font-size: 10px; text-transform: uppercase; letter-spacing: 0.03em; }
  table.data td { border: 1px solid #000; padding: 4px 5px; font-size: 10.5px; vertical-align: top; }
  table.data td.num, table.data th.num { text-align: right; }
  table.data td.soa-cat { color: ${SOA_MAROON}; font-weight: 700; vertical-align: top; }
  table.data tr.total td { font-weight: 700; background: #f8fafc; }
  .soa-c-cat { width: 12%; }
  .soa-c-code { width: 12%; }
  .soa-c-name { width: 26%; }
  .soa-c-amt { width: 12.5%; }
  .soa-desc { font-size: 9.5px; color: #334155; margin-top: 2px; }
  .soa-bal { color: #cc0000; font-weight: 700; }
  .soa-pay { width: 100%; max-width: 640px; }
  .soa-remark { margin-top: 10px; font-size: 10.5px; }
  .soa-remark b { color: ${SOA_MAROON}; }
  .soa-note { margin: 10px 0 0; font-size: 10px; color: #444; }
  @page { size: A4 portrait; margin: 10mm; }
`

/** Full printable document (styles + body) for an Insurance Claim statement. */
export function buildInsuranceClaimSoaDocument(
  claim: InsuranceClaimDetail,
  opts: InsuranceClaimSoaOptions = {},
): string {
  const body = buildInsuranceClaimSoaHtml(claim, opts)
  const title = `Insurance Claim Statement — ${claim.name}`
  return `<!doctype html><html><head><meta charset="utf-8"><title>${escapeHtml(
    title,
  )}</title><style>${INSURANCE_CLAIM_SOA_STYLES}</style></head><body>${body}</body></html>`
}

export interface InsuranceClaimSoaPrintOptions {
  currency?: string
  /** Cost Center whose Letter Head is used (falls back to the default letter head). */
  costCenter?: string
}

/**
 * Print an Insurance Claim the way the Statement of Account prints.
 *
 * The window is opened up-front (still inside the click handler) so browsers do
 * not treat it as a blocked pop-up while the claim detail is being fetched.
 *
 * Returns `false` when the pop-up was blocked.
 */
export async function printInsuranceClaimSoa(
  claimName: string,
  opts: InsuranceClaimSoaPrintOptions = {},
): Promise<boolean> {
  const name = (claimName || '').trim()
  if (!name) throw new Error('Insurance claim name is required')

  const win = typeof window !== 'undefined' ? window.open('', '_blank', 'width=1200,height=900') : null
  if (!win) return false

  try {
    win.document.write(
      `<!doctype html><html><head><meta charset="utf-8"><title>Preparing statement…</title></head>
      <body style="font-family:Arial,Helvetica,sans-serif;font-size:13px;color:#475569;padding:24px">Preparing insurance claim statement…</body></html>`,
    )
    win.document.close()

    const claim = await fetchInsuranceClaimDetail(name)
    if (!claim) throw new Error(`Insurance claim ${name} not found`)

    const letterHead = await fetchCostCenterLetterHead(opts.costCenter, {
      patient: claim.patient,
      referenceType: claim.reference_doctype || undefined,
      referenceName: claim.reference_name || undefined,
    }).catch((): LetterHeadHtml => ({ content: '', footer: '' }))

    if (win.closed) return false

    win.document.open()
    win.document.write(
      buildInsuranceClaimSoaDocument({ ...claim, name: claim.name || name }, {
        currency: opts.currency,
        letterHead,
      }),
    )
    win.document.close()

    // Give the letter head images a moment to settle before printing.
    window.setTimeout(() => {
      try {
        if (!win.closed) {
          win.focus()
          win.print()
        }
      } catch {
        /* window closed by the user */
      }
    }, 350)
    return true
  } catch (err) {
    try {
      win.close()
    } catch {
      /* ignore */
    }
    throw err
  }
}
