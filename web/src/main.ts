import { mount } from 'svelte';
import './app.css';
import App from './App.svelte';

const target = document.getElementById('app');
if (!target) throw new Error('#app missing');

// iOS Safari only applies :active (the press states in app.css) when a touch listener exists.
document.addEventListener('touchstart', () => {}, { passive: true });

export default mount(App, { target });
