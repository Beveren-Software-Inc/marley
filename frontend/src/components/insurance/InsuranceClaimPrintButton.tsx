import { useState } from 'react'
import { Loader2, Printer } from 'lucide-react'
import { useCareContext } from '../../providers/CareContextProvider'
import { toast } from '../../hooks/useToast'
import { printInsuranceClaimSoa } from '../../utils/printInsuranceClaimSoa'

interface InsuranceClaimPrintButtonProps {
  /** Insurance Claim document name, e.g. `HR-INS-2026-00001`. */
  claimName: string
  /** Currency used for amount columns; defaults to the company currency. */
  currency?: string
  /** Cost Center whose letter head is used; defaults to the user's cost center. */
  costCenter?: string
  /** Optional label rendered next to the printer icon. */
  label?: string
  className?: string
  ariaLabel?: string
  title?: string
}

const defaultClass =
  'inline-flex items-center justify-center w-8 h-8 rounded border border-slate-300 bg-white text-primary hover:bg-slate-50 hover:text-slate-800 transition-colors disabled:opacity-60 disabled:cursor-not-allowed'

/**
 * Prints an Insurance Claim in the Statement of Account style
 * (letter head + claim details + service table + claim summary).
 */
export function InsuranceClaimPrintButton({
  claimName,
  currency,
  costCenter,
  label,
  className = defaultClass,
  ariaLabel = 'Print statement',
  title = 'Print statement (SOA)',
}: InsuranceClaimPrintButtonProps) {
  const { companyCurrency, userCostCenter } = useCareContext()
  const [printing, setPrinting] = useState(false)

  const handlePrint = async () => {
    if (printing || !claimName) return
    setPrinting(true)
    try {
      const opened = await printInsuranceClaimSoa(claimName, {
        currency: (currency || companyCurrency || '').toUpperCase(),
        costCenter: costCenter || userCostCenter,
      })
      if (!opened) {
        toast.error('Pop-up blocked — allow pop-ups for this site to print the claim')
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to print insurance claim')
    } finally {
      setPrinting(false)
    }
  }

  return (
    <button
      type="button"
      onClick={(event) => {
        event.stopPropagation()
        void handlePrint()
      }}
      disabled={printing}
      className={className}
      aria-label={ariaLabel}
      title={title}
    >
      {printing ? (
        <Loader2 className="w-4 h-4 animate-spin" aria-hidden="true" />
      ) : (
        <Printer className="w-4 h-4" aria-hidden="true" />
      )}
      {label ? <span>{printing ? 'Preparing…' : label}</span> : null}
    </button>
  )
}
