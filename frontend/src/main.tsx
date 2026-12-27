import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { App } from './App'
import './app.css'
import './front.css'
import { ApiError } from './lib/api'
import { Messages } from './ui/kit'
import { startMotion } from './ui/motion'
import { applyTheme } from './ui/theme'

applyTheme()

const client = new QueryClient({
  defaultOptions: { queries: { staleTime: 5_000, retry: (n, e) => n < 2 && !(e instanceof ApiError && e.status >= 400 && e.status < 500) } },
})

const root = document.getElementById('root')!
startMotion(root)
createRoot(root).render(
  <StrictMode>
    <QueryClientProvider client={client}>
      <BrowserRouter><Messages><App /></Messages></BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
)
