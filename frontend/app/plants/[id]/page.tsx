import PlantWorkspace from '../PlantWorkspace';
export default async function Page({ params, searchParams }: { params: Promise<{ id: string }>; searchParams: Promise<{ phase?: string | string[] }> }) {
  const { id } = await params, { phase } = await searchParams;
  return <PlantWorkspace key={id} id={id} phase={phase === 'substances' || phase === 'plant' || phase === 'results' ? phase : 'cover'} />;
}
