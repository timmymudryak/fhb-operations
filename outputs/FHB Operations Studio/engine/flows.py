import json
import uuid
from paths import ROOT, EXCHANGE, atomic

# Name, native workflow ID, report name, data passed to this workflow.
REPORTS = {
    'tasks': ('Task ownership and deadlines','FHBTaskDesk00001','Task ownership and deadlines',['captured','tasks','taskReview']),
    'deals': ('Signed deal handoffs','FHBDealDesk00001','Signed deal handoff report',['captured','captureStarted','reviewAt','tasks','deals','outsideDeals','signedHistory']),
    'finance': ('Closing and finance controls','FHBFinance000001','Finance and closing controls',['finance','foundation']),
    'marketing': ('Marketing source and spend','FHBMarketing0001','Marketing source and spend',['marketing','foundation']),
    'handoffs': ('Internal handoff intake','FHBHandoff000001','Internal handoff register',['intake']),
    'health': ('Source coverage and freshness','FHBHealth0000001','Source coverage and freshness',['captured','tasks','deals','reviewAt','finance','marketing','gaps','intake']),
}
FLOWS = {**REPORTS,
    'ai': ('Local AI drafting desk','FHBLocalAI000001','Local AI draft',[]),
    'training': ('Training handoffs','FHBTraining00001','Training handoffs',[]),
    'sourceaudit': ('Nucleus source reconciliation','FHBSourceAudit01','Nucleus source reconciliation',[]),
    'portfolio': ('Leo portfolio inventory','FHBPortfolio0001','Leo portfolio inventory',[]),
    'signed-draft': ('Signed deal evidence drafts','FHBSignedDraft01','Signed deal evidence drafts',[]),
}
ENGINE=ROOT/'engine'
def workflow(key):
    name,wid,title,_=FLOWS[key];nodes=[]
    def add(label,kind,version,params):
        nodes.append(dict(id=str(uuid.uuid5(uuid.NAMESPACE_URL,'fhb:'+wid+':'+label)),name=label,
                          type='n8n-nodes-base.'+kind,typeVersion=version,position=[len(nodes)*240,60],parameters=params))
    add('Run on demand','manualTrigger',1,{})
    add('Load the source file','readWriteFile',1,{'operation':'read','fileSelector':str(EXCHANGE/'input'/(key+'.json')),'options':{}})
    add('Read the input packet','extractFromFile',1,{'operation':'fromJson','binaryPropertyName':'data','destinationKey':'packet','options':{'encoding':'utf8'}})
    def code(label,text):add(label,'code',2,{'mode':'runOnceForAllItems','language':'javaScript','jsCode':text})
    if key in ('ai','signed-draft'):
        code('Build the question and source excerpts',(ENGINE/(key+'-request.js')).read_text())
        add('Ask the model on this Mac','httpRequest',4.2,{'method':'POST','url':'http://127.0.0.1:5796/v1/chat/completions',
            'sendBody':True,'specifyBody':'json','jsonBody':'={{ $json.request }}','options':{'timeout':120000}})
        code('Check the quoted evidence',(ENGINE/(key+'-render.js')).read_text())
    else:
        parts = ['common.js'] + (['deal-actions.js'] if key == 'deals' else []) + [key+'.js']
        code('Build the report','\n'.join((ENGINE/part).read_text() for part in parts))
    add('Format the Obsidian note','convertToFile',1.1,{'operation':'toText','sourceProperty':'markdown','options':{'fileName':key+'.md'}})
    add('Save the rendered note','readWriteFile',1,{'operation':'write','fileName':str(EXCHANGE/'out'/(key+'.md')),'dataPropertyName':'data','options':{}})
    connections={a['name']:{'main':[[{'node':b['name'],'type':'main','index':0}]]} for a,b in zip(nodes,nodes[1:])}
    if key=='deals':
        add('Format owner decisions','convertToFile',1.1,{'operation':'toText','sourceProperty':'ownerDesk','options':{'fileName':'signed-owner-desk.json'}})
        add('Save owner decisions','readWriteFile',1,{'operation':'write','fileName':str(EXCHANGE/'out/signed-owner-desk.json'),'dataPropertyName':'data','options':{}})
        connections['Build the report']['main'][0].append({'node':'Format owner decisions','type':'main','index':0})
        connections['Format owner decisions']={'main':[[{'node':'Save owner decisions','type':'main','index':0}]]}
    return dict(id=wid,name='FHB · '+name,nodes=nodes,connections=connections,active=False,
                settings={'executionOrder':'v1','saveManualExecutions':False,'saveDataSuccessExecution':'none',
                          **({'saveDataErrorExecution':'none'} if key in ('signed-draft','portfolio') else {})},pinData={})
if __name__=='__main__':
    for k in FLOWS:
        atomic(ROOT/'Workflows'/(k+'.json'),json.dumps(workflow(k),indent=2)+'\n')
