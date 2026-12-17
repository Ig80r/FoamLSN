"""Incompressible single-fluid closures registered by OpenCFD v2606.

Order describes typical whole-case cost at suitable resolution, not a timing
benchmark of the closure on an identical mesh. Ties deliberately share a class.
Source: https://api.openfoam.com/2606/turbulentTransportModels_8C_source.html
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class FlowModel:
    key: str
    name: str
    family: str
    cost: int
    fields: tuple = ()
    description: str = ''
    transient_only: bool = False
    three_dimensional: bool = False
    minimum_version: int = 2512
    low_re: bool = False
    cfdem_only: bool = False

    @property
    def cost_label(self):
        return ('Muito baixo','Baixo','Moderado','Alto','Muito alto','Muito alto')[self.cost]

    @property
    def label(self):
        return self.name if self.family=='Laminar' else f'{self.family} · {self.name}'

    @property
    def simulation_type(self):
        return 'LES' if self.family in ('LES','DES') else 'RAS' if self.family in ('RANS','SAS') else 'laminar'

    @property
    def initial_fields(self):
        return ('k','epsilon') if self.key=='q_zeta' else self.fields


def model(key,name,family,cost,fields=(),description='',**options):
    return FlowModel(key,name,family,cost,tuple(fields.split()) if isinstance(fields,str) else fields,description,**options)


# Stable keys of the original five RANS models remain valid in saved projects.
_MODELS = (
    model('laminar','Laminar','Laminar',0,description='Sem fechamento turbulento. Adequado quando a turbulência é desprezível; não representa DNS automaticamente.'),
    model('sa','SpalartAllmaras','RANS',1,'nuTilda','Uma equação de viscosidade modificada. Usado em camadas limites e aerodinâmica.'),
    model('ke','kEpsilon','RANS',2,'k epsilon','k-ε padrão: turbulência desenvolvida e mistura longe das paredes.'),
    model('ko','kOmega','RANS',2,'k omega','k-ω padrão: camada limite; sensível à condição de ω na entrada.'),
    model('rng','RNGkEpsilon','RANS',2,'k epsilon','k-ε RNG: deformação e recirculação.'),
    model('realizable','realizableKE','RANS',2,'k epsilon','k-ε realizável: jatos, recirculação e deformação.'),
    model('sst','kOmegaSST','RANS',2,'k omega','k-ω SST: gradientes adversos e separação da camada limite.'),
    model('geko','GEKO','RANS',2,'k omega','k-ω generalizado com coeficientes de calibração. Requer OpenFOAM v2606.',minimum_version=2606),
    model('lam_bremhorst','LamBremhorstKE','RANS',2,'k epsilon','k-ε de baixo Reynolds. Requer resolver a subcamada viscosa (y+ próximo de 1).',low_re=True),
    model('launder_sharma','LaunderSharmaKE','RANS',2,'k epsilon','k-ε de baixo Reynolds com amortecimento junto à parede; requer y+ próximo de 1.',low_re=True),
    model('lien_leschziner','LienLeschziner','RANS',2,'k epsilon','k-ε de baixo Reynolds para camada limite; requer y+ próximo de 1.',low_re=True),
    model('q_zeta','qZeta','RANS',2,'q zeta','Modelo q-ζ de baixo Reynolds; resolve a região viscosa junto à parede.',low_re=True),
    model('shih','ShihQuadraticKE','RANS',2,'k epsilon','Viscosidade turbulenta não linear com correção quadrática das tensões.'),
    model('lien_cubic','LienCubicKE','RANS',2,'k epsilon','Viscosidade turbulenta não linear com termos cúbicos e tratamento de baixo Reynolds.',low_re=True),
    model('kklomega','kkLOmega','RANS',3,'kt kl omega','Transição laminar-turbulenta com energias laminar e turbulenta. Requer resolução de parede fina.',low_re=True),
    model('sst_lm','kOmegaSSTLM','RANS',3,'k omega gammaInt ReThetat','Transição γ-Reθ de Langtry–Menter: quatro equações e condições de entrada específicas.'),
    model('phitf','kEpsilonPhitF','RANS',3,'k epsilon phit f','Quatro equações com relaxação elíptica; requer resolver a região próxima à parede.',low_re=True),
    model('v2f','v2f','RANS',3,'k epsilon v2 f','Relaxação elíptica de quatro equações disponível no perfil CFDEM Foundation 6.',low_re=True,cfdem_only=True),
    model('lrr','LRR','RANS',3,'R epsilon','Transporte das seis componentes das tensões de Reynolds e da dissipação; maior custo por célula.'),
    model('ssg','SSG','RANS',3,'R epsilon','Tensões de Reynolds com redistribuição pressão-deformação não linear.'),
    model('ebrsm','EBRSM','RANS',3,'R epsilon f','Tensões de Reynolds com mistura elíptica. Requer y+ próximo de 1.',low_re=True),
    model('sst_sas','kOmegaSSTSAS','SAS',4,'k omega','Modelo adaptativo de escala. Use 3D transiente e resolução para as estruturas resolvidas.',transient_only=True,three_dimensional=True),
    *(model(key,name,'DES',4,fields,'Híbrido RANS/LES: malha 3D, transiente e resolução da região de estruturas resolvidas.',
             transient_only=True,three_dimensional=True)
      for key,name,fields in (
          ('sa_des','SpalartAllmarasDES','nuTilda'),('sa_ddes','SpalartAllmarasDDES','nuTilda'),
          ('sa_iddes','SpalartAllmarasIDDES','nuTilda'),('sst_des','kOmegaSSTDES','k omega'),
          ('sst_ddes','kOmegaSSTDDES','k omega'),('sst_iddes','kOmegaSSTIDDES','k omega'))),
    *(model(key,name,'LES',5,fields,description,transient_only=True,three_dimensional=True)
      for key,name,fields,description in (
          ('smagorinsky','Smagorinsky','','Submalha algébrica de Smagorinsky. Requer 3D transiente e malha que resolva os grandes turbilhões.'),
          ('wale','WALE','','Viscosidade de submalha com adaptação perto das paredes. Requer 3D transiente e malha adequada.'),
          ('sigma','sigma','','Fechamento algébrico baseado nos valores singulares do gradiente de velocidade. Requer 3D transiente.'),
          ('les_keqn','kEqn','k','Uma equação para energia de submalha. Requer 3D transiente e resolução LES.'),
          ('dynamic_keqn','dynamicKEqn','k','Energia de submalha com coeficiente dinâmico e filtragem. Requer 3D transiente.'),
          ('dynamic_lagrangian','dynamicLagrangian','flm fmm','Coeficiente dinâmico com média lagrangiana e duas equações auxiliares. Requer 3D transiente.'),
          ('deardorff','DeardorffDiffStress','R','Transporte das seis tensões de submalha. Requer 3D transiente e resolução LES.'))),
)
FLOW_CATALOG = {item.key:item for item in _MODELS}
FLOW_MODELS = {key:item.label for key,item in FLOW_CATALOG.items()}
RAS_MODELS = {key:item.name for key,item in FLOW_CATALOG.items() if item.simulation_type=='RAS'}
LES_MODELS = {key:item.name for key,item in FLOW_CATALOG.items() if item.simulation_type=='LES'}
FLOW_REGIMES = {'steady','transient',*RAS_MODELS,*(key+'_transient' for key in (*RAS_MODELS,*LES_MODELS))}


def availability(item,*,planar=False,version='2606',coupled=False):
    if item.three_dimensional and planar:
        return 'Requer geometria 3D e regime transiente.'
    if coupled and item.key in ('geko','ebrsm','phitf','sigma','sst_ddes','sst_iddes'):
        return 'Indisponível no perfil CFDEM com OpenFOAM Foundation 6.'
    if not coupled and item.cfdem_only:
        return 'Disponível somente no perfil CFDEM com OpenFOAM Foundation 6.'
    if not coupled and int(version)<item.minimum_version:
        return f'Requer OpenFOAM v{item.minimum_version} ou mais recente.'
    return ''
