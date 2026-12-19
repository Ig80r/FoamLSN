"""Scrollable model catalog with cost and compatibility visible together."""
from .frontend import widgets as tk
from .frontend import ttk
from .flow_models import FLOW_CATALOG,availability


def show_model_help(parent,item):
    window=tk.Toplevel(parent);window.title('Ajuda · '+item.name);window.transient(parent)
    panel=ttk.Frame(window,padding=20);panel.pack(fill='both',expand=True)
    family={'Laminar':'Resolve o escoamento sem fechamento de turbulência.',
            'RANS':'Calcula o efeito médio da turbulência. Em transiente, é chamado URANS.',
            'SAS':'Adapta as escalas resolvidas em uma simulação transiente tridimensional.',
            'DES':'Combina uma região RANS com resolução de grandes estruturas em outras regiões.',
            'LES':'Resolve os grandes turbilhões e modela o efeito das escalas menores.'}[item.family]
    requirements=('3D transiente. Um domínio estreito só pode usar este modelo se continuar sendo uma malha 3D '
                  'com resolução suficiente em Z. Uma lâmina 2D com faces empty não representa LES.'
                  if item.three_dimensional else 'Disponível em 2D e 3D, permanente ou transiente.')
    blocks=(item.name,family,item.description,'Uso: '+requirements,
            f'Custo típico: {item.cost_label.lower()}. A malha, Δt e convergência podem mudar a ordem.',
            'Campos de transporte: '+(', '.join(item.fields) or 'nenhuma equação auxiliar')+'.')
    for index,text in enumerate(blocks):
        ttk.Label(panel,text=text,wraplength=560,justify='left',style='Section.TLabel' if index==0 else 'TLabel').pack(anchor='w',pady=(0,9))
    ttk.Button(panel,text='Fechar',command=window.destroy).pack(anchor='e')
    window.bind('<Escape>',lambda _:window.destroy())
    return window


class FlowModelPicker(tk.Toplevel):
    def __init__(self,parent,current,on_apply,*,planar,version,coupled):
        super().__init__(parent)
        self.title('Modelos de escoamento · menor → maior custo típico')
        self.transient(parent);self.geometry('940x640');self.minsize(690,470)
        self.on_apply=on_apply;self.context=dict(planar=planar,version=version,coupled=coupled)
        panel=ttk.Frame(self,padding=16);panel.pack(fill='both',expand=True)
        ttk.Label(panel,text='Modelos incompressíveis · custo típico crescente',style='Section.TLabel').pack(anchor='w')
        explanation=ttk.Label(panel,text='A ordem é aproximada. Malha, Δt, tempo simulado, convergência e hardware podem mudar o custo.',
                              wraplength=850,justify='left')
        explanation.pack(anchor='w',pady=(5,10))
        ttk.Label(panel,text='Filtrar por nome ou família').pack(anchor='w')
        self.search=tk.StringVar();self.search.trace_add('write',lambda *_:self.refresh())
        ttk.Entry(panel,textvariable=self.search).pack(fill='x',pady=(0,8))
        grid=ttk.Frame(panel);grid.pack(fill='both',expand=True)
        self.table=ttk.Treeview(grid,columns=('model','family','cost','status','help'),show='headings',selectmode='browse',height=16)
        for key,title,width in (('model','Modelo',225),('family','Família',85),('cost','Custo típico',125),('status','Uso',265),('help','Ajuda',70)):
            self.table.heading(key,text=title);self.table.column(key,width=width,minwidth=60,stretch=key in ('model','status'))
        scroll=ttk.Scrollbar(grid,orient='vertical',command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set);self.table.pack(side='left',fill='both',expand=True);scroll.pack(side='right',fill='y')
        self.table.bind('<<TreeviewSelect>>',self.describe);self.table.bind('<Double-1>',lambda _:self.apply())
        self.table.bind('<Button-1>',self._help_click)
        self.table.bind('<F1>',lambda _:self.help_selected())
        self.detail=ttk.Label(panel,wraplength=850,justify='left');self.detail.pack(fill='x',pady=12)
        panel.bind('<Configure>',lambda event:[widget.configure(wraplength=max(240,event.width-32))
                                              for widget in (self.detail,explanation)])
        actions=ttk.Frame(panel);actions.pack(fill='x')
        ttk.Button(actions,text='Fechar',command=self.destroy).pack(side='right')
        self.apply_button=ttk.Button(actions,text='Usar modelo',style='Accent.TButton',command=self.apply)
        self.apply_button.pack(side='right',padx=8)
        # Reserve the description and action area before allocating the table.
        self.detail.pack_forget();actions.pack_forget();grid.pack_forget()
        actions.pack(side='bottom',fill='x')
        self.detail.pack(side='bottom',fill='x',pady=12)
        grid.pack(fill='both',expand=True)
        self.refresh()
        current=current if self.table.exists(current) else self.table.get_children()[0]
        self.table.selection_set(current);self.table.see(current);self.describe()
        self.bind('<Escape>',lambda _:self.destroy())

    def refresh(self):
        selected=self.table.selection()
        self.table.delete(*self.table.get_children())
        query=self.search.get().casefold().strip()
        for key,item in FLOW_CATALOG.items():
            if availability(item,**self.context):continue
            if query in ('laminar','rans','sas','des','les'):
                if item.family.casefold()!=query:continue
            elif query and query not in f'{item.name} {item.family} {item.description}'.casefold():continue
            usage='3D transiente' if item.three_dimensional else '2D/3D · permanente/transiente'
            self.table.insert('','end',iid=key,values=(item.name,item.family,item.cost_label,usage,'(?)'))
        if selected and self.table.exists(selected[0]):self.table.selection_set(selected)
        self.describe()

    def describe(self,_event=None):
        selected=self.table.selection()
        if not selected:
            self.detail.configure(text='Selecione um modelo para conferir seus requisitos.');self.apply_button.configure(state='disabled');return
        item=FLOW_CATALOG[selected[0]];reason=availability(item,**self.context)
        fields=', '.join(item.fields) or 'nenhum campo de transporte adicional'
        self.detail.configure(text=f'{item.description}\nCampos: {fields}. '+(reason or ''))
        self.apply_button.configure(state='disabled' if reason else 'normal')

    def apply(self):
        selected=self.table.selection()
        if selected and not availability(FLOW_CATALOG[selected[0]],**self.context):
            self.on_apply(selected[0]);self.destroy()

    def _help_click(self,event):
        row=self.table.identify_row(event.y)
        if row and self.table.identify_column(event.x)=='#5':
            self.table.selection_set(row);self.help_selected();return 'break'

    def help_selected(self):
        selected=self.table.selection()
        if selected:return show_model_help(self,FLOW_CATALOG[selected[0]])
