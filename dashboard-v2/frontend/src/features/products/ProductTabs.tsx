import { NavLink } from 'react-router-dom';

const tabClass = ({ isActive }: { isActive: boolean }) => `product-tab ${isActive ? 'active' : ''}`;

/** The two views of the Product module. */
export function ProductTabs() {
  return <nav className="product-tabs" aria-label="Product views">
    <NavLink end className={tabClass} to="/products">Comparison</NavLink>
    <NavLink className={tabClass} to="/products/map">Price Map</NavLink>
  </nav>;
}
