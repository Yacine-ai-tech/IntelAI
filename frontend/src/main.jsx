import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import App from './App'
import { AuthProvider } from './context/AuthContext'
import { I18nProvider } from './i18n/I18nContext'
import { QueryProvider } from './QueryClient'
import './index.css'

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <QueryProvider>
      <BrowserRouter>
        <I18nProvider>
          <AuthProvider>
            <App />
          </AuthProvider>
        </I18nProvider>
      </BrowserRouter>
    </QueryProvider>
  </React.StrictMode>
)

// Optional usage analytics, off unless the build sets VITE_ANALYTICS_SRC. The script honours
// Do Not Track and Global Privacy Control.
const analyticsSrc = import.meta.env.VITE_ANALYTICS_SRC;
if (analyticsSrc) {
  const script = document.createElement("script");
  script.defer = true;
  script.src = analyticsSrc;
  script.dataset.service = "IntelAI";
  script.dataset.source = "demo";
  document.head.appendChild(script);
}
