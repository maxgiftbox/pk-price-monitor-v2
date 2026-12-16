import { useCallback, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';

import { ComparisonBoard } from '../features/products/ComparisonBoard';
import { ProductSelector } from '../features/products/ProductSelector';
import { productApi } from '../lib/api';
import type { ProductSkuOption } from '../types/product';
import { ProductTabs } from '../features/products/ProductTabs';

export function ProductIntelligencePage() {
  const [venture, setVenture] = useState('PK');
  const [brand, setBrand] = useState('');
  const [model, setModel] = useState('');
  const [memory, setMemory] = useState('');
  const [skuId, setSkuId] = useState('');
  const [selected, setSelected] = useState<ProductSkuOption[]>([]);
  const [pickerOpen, setPickerOpen] = useState(true);
  const [differencesOnly, setDifferencesOnly] = useState(false);
  const onPickerOpen = useCallback((open: boolean) => setPickerOpen(open), []);

  const params = useMemo(() => {
    const result = new URLSearchParams();
    result.append('venture', venture);
    if (brand) result.append('brand', brand);
    if (model) result.append('model', model);
    return result;
  }, [venture, brand, model]);

  const filterQuery = useQuery({
    queryKey: ['product-filters', params.toString()],
    queryFn: () => productApi.filters(params),
  });
  const comparisonQuery = useQuery({
    queryKey: ['product-comparison', selected.map((item) => item.skuId)],
    queryFn: () => productApi.compare(selected.map((item) => item.skuId)),
    enabled: selected.length > 0,
    placeholderData: (previous) => previous,
    // Right after a server restart the MRP is still loading; fetch again until it is in.
    refetchInterval: (query) => (query.state.data?.meta.pricingPending ? 5000 : false),
  });

  const options = filterQuery.data?.options;
  const visibleSkus = (options?.skus ?? []).filter((sku) => !memory || sku.memory === memory);

  function changeVenture(value: string) {
    setVenture(value); setBrand(''); setModel(''); setMemory(''); setSkuId('');
  }
  function changeBrand(value: string) {
    setBrand(value); setModel(''); setMemory(''); setSkuId('');
  }
  function changeModel(value: string) {
    setModel(value); setMemory(''); setSkuId('');
  }
  function changeMemory(value: string) {
    setMemory(value); setSkuId('');
  }
  function addSku() {
    const chosen = visibleSkus.find((sku) => sku.skuId === skuId);
    if (chosen && selected.length < 6 && !selected.some((item) => item.skuId === chosen.skuId)) {
      setSelected((current) => [...current, chosen]);
      setSkuId('');
    }
  }

  return <div className="product-page">
    <header className="product-toolbar">
      <ProductTabs />
      <div className="product-toolbar-title">
        <h1>Product comparison</h1>
        <span title="Product data updated">
          Specs {filterQuery.data?.meta.dataAsOf ?? '—'}{filterQuery.data?.meta.stale ? ' · saved snapshot' : ''}
        </span>
      </div>
      <div className="product-chips">
        {selected.map((sku) => <button key={sku.skuId} type="button" className="product-chip"
          onClick={() => setSelected((items) => items.filter((item) => item.skuId !== sku.skuId))} title="Remove from comparison">
          <span>{sku.venture} · {sku.label}</span><strong aria-hidden="true">×</strong>
        </button>)}
      </div>
      <div className="product-toolbar-actions">
        {selected.length > 1 && <label className="product-diff-toggle">
          <input type="checkbox" checked={differencesOnly} onChange={(event) => setDifferencesOnly(event.target.checked)} />
          Differences only
        </label>}
        {selected.length > 0 && <button type="button" className="product-clear-button" onClick={() => setSelected([])}>Clear all</button>}
        <ProductSelector
          open={pickerOpen} onOpenChange={onPickerOpen}
          ventures={options?.ventures?.length ? options.ventures : ['PK']} venture={venture} onVenture={changeVenture}
          brands={options?.brands ?? []} models={options?.models ?? []}
          memories={options?.memories ?? []} skus={visibleSkus}
          brand={brand} model={model} memory={memory} skuId={skuId} selected={selected}
          onBrand={changeBrand} onModel={changeModel} onMemory={changeMemory} onSku={setSkuId}
          onAdd={addSku}
        />
      </div>
    </header>

    {filterQuery.isError && !filterQuery.data && <div className="product-error-banner">
      <span>Product data is temporarily unavailable.</span>
      <button type="button" onClick={() => filterQuery.refetch()}>Retry</button>
    </div>}
    {comparisonQuery.isError && <div className="product-error-banner">
      <span>Could not refresh the comparison. The previous result remains visible where available.</span>
      <button type="button" onClick={() => comparisonQuery.refetch()}>Retry</button>
    </div>}
    <ComparisonBoard
      data={selected.length > 0 ? comparisonQuery.data : undefined}
      loading={selected.length > 0 && comparisonQuery.isLoading}
      differencesOnly={differencesOnly}
    />
  </div>;
}
