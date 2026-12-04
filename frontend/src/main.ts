import { createApp } from 'vue'
import App from './App.vue'
import router from './router'
import { installChunkErrorRecovery } from './utils/asyncChunk'
import './style.css'

installChunkErrorRecovery(router)
createApp(App).use(router).mount('#app')
