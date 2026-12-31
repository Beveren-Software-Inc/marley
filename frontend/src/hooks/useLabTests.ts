import { useState, useEffect, useCallback } from 'react'
import { fetchLabTests, type LabTest } from '../services/labTests'

export function useLabTests(
  patient?: string,
  status?: string,
  pendingReview: boolean = false,
  isOutsourced?: boolean,
  fromDate?: string,
  toDate?: string,
  template?: string,
  practitioner?: string,
  byNurse?: boolean,
  limit: number = 20,
  offset: number = 0,
  enabled: boolean = true,
  pipelinePending: boolean = false,
  /** When true, pages with offset > 0 append instead of replace (card Load more). */
  appendOnOffset?: boolean,
  isLegacyImport?: boolean,
  /** Doctor soft default: page Pending Review units first without filtering them alone. */
  prioritizePendingReview?: boolean,
  /** Navbar branch (Cost Center). */
  costCenter?: string,
  /** OP / IP selected in the header; empty shows both. */
  careType?: 'OP' | 'IP' | null,
) {
  const [labTests, setLabTests] = useState<LabTest[]>([])
  const [totalCount, setTotalCount] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<Error | null>(null)

  const loadLabTests = useCallback(async () => {
    if (!enabled) return
    try {
      setLoading(true)
      setError(null)
      const response = await fetchLabTests(
        limit,
        offset,
        patient,
        status,
        pendingReview,
        isOutsourced,
        fromDate,
        toDate,
        template,
        practitioner,
        byNurse,
        pipelinePending,
        isLegacyImport,
        prioritizePendingReview,
        costCenter,
        careType,
      )
      const shouldAppend = Boolean(appendOnOffset && (offset ?? 0) > 0)
      setLabTests((prev) => (shouldAppend ? [...prev, ...response.data] : response.data))
      setTotalCount(response.total_count)
    } catch (err) {
      setError(err instanceof Error ? err : new Error('Failed to fetch lab tests'))
    } finally {
      setLoading(false)
    }
  }, [enabled, patient, status, pendingReview, isOutsourced, fromDate, toDate, template, practitioner, byNurse, limit, offset, pipelinePending, appendOnOffset, isLegacyImport, prioritizePendingReview, costCenter, careType])

  useEffect(() => {
    loadLabTests()
  }, [loadLabTests])

  return {
    labTests,
    totalCount,
    loading,
    error,
    refetch: loadLabTests,
  }
}





