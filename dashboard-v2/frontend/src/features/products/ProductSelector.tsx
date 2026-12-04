import { useEffect, useRef } from 'react';

import type { ProductSkuOption } from '../../types/product';

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  ventures: string[];
  venture: string;
  onVenture: (value: string) => void;
  brands: string[];
  models: string[];
  memories: string[];
  skus: ProductSkuOption[];
  brand: string;
  model: string;
  memory: string;
  skuId: string;
  selected: ProductSkuOption[];
  onBrand: (value: string) => void;
  onModel: (value: string) => void;
  onMemory: (value: string) => void;
  onSku: (value: string) => void;
  onAdd: () => void;
}

function SelectField({ label, value, options, onChange, disabled = false }: {
  label: string;
  value: string;
  options: { value: string; label: string }[];
  onChange: (value: string) => void;
  disabled?: boolean;
}) {
  return <label className="product-select-field">
    <span>{label}</span>
    <select value={value} onChange={(event) => onChange(event.target.value)} disabled={disabled}>
      <option value="">Select {label.toLowerCase()}</option>
      {options.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
    </select>
  </label>;
}

/** "Add product" button with the Market → Brand → Model → Memory → SKU filters in a popover. */
export function ProductSelector(props: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const { open, onOpenChange } = props;

  useEffect(() => {
    if (!open) return undefined;
    const close = (event: MouseEvent | KeyboardEvent) => {
      if (event instanceof KeyboardEvent ? event.key === 'Escape' : !ref.current?.contains(event.target as Node)) {
        onOpenChange(false);
      }
    };
    document.addEventListener('mousedown', close);
    document.addEventListener('keydown', close);
    return () => {
      document.removeEventListener('mousedown', close);
      document.removeEventListener('keydown', close);
    };
  }, [open, onOpenChange]);

  const full = props.selected.length >= 6;
  return <div className="product-picker" ref={ref}>
    <button type="button" className="product-picker-button" aria-expanded={open} aria-haspopup="dialog"
      onClick={() => onOpenChange(!open)} disabled={full && !open} title={full ? 'Up to six products can be compared' : undefined}>
      + Add product
    </button>
    {open && <div className="product-picker-popover" role="dialog" aria-label="Add a product to the comparison">
      <label className="product-select-field">
        <span>Market</span>
        <select value={props.venture} onChange={(event) => props.onVenture(event.target.value)}>
          {props.ventures.map((value) => <option key={value} value={value}>{value}</option>)}
        </select>
      </label>
      <SelectField label="Brand" value={props.brand} onChange={props.onBrand}
        options={props.brands.map((value) => ({ value, label: value }))} />
      <SelectField label="Model" value={props.model} onChange={props.onModel} disabled={!props.brand}
        options={props.models.map((value) => ({ value, label: value }))} />
      <SelectField label="Memory" value={props.memory} onChange={props.onMemory} disabled={!props.model}
        options={props.memories.map((value) => ({ value, label: value }))} />
      <SelectField label="SKU" value={props.skuId} onChange={props.onSku} disabled={!props.model}
        options={props.skus.map((sku) => ({ value: sku.skuId, label: sku.label }))} />
      <button className="product-add-button" type="button" onClick={props.onAdd}
        disabled={!props.skuId || full || props.selected.some((item) => item.skuId === props.skuId)}>
        Add to comparison
      </button>
      <p className="product-picker-hint">{props.selected.length}/6 selected · the panel stays open so you can add several</p>
    </div>}
  </div>;
}
