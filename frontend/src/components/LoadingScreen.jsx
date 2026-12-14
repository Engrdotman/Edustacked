export default function LoadingScreen({ message = 'Getting your workspace ready…' }) {
  return (
    <main className="loading-screen" role="status" aria-live="polite" aria-atomic="true">
      <section className="loading-card">
        <span className="loading-spinner" aria-hidden="true" />
        <p className="loading-message">{message}</p>
      </section>
    </main>
  )
}
