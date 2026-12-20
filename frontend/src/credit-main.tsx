import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './styles.css';
import './deslop.css';
import Portal from './credit/Portal';

createRoot(document.getElementById('root')!).render(<StrictMode><Portal /></StrictMode>);
