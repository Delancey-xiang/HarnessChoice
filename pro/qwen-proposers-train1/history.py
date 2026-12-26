"""Read the two historical official verdicts for each task and target."""
from evaluate import B, OLD, TASKS, read, write, v

def main():
    v.ROOT.mkdir(exist_ok=True)
    for role in 'SL':
        baselines=[]
        choices=[]
        for i,task in enumerate(TASKS,1):
            run,=(B/'runs'/f'{role}{i:02d}').glob('*/elapsed.txt')
            h0=v.summarize(run.parent)
            ds=read(OLD/'runs'/role/'Choose-One'/f'{i:02d}'/'cell.json')
            for data,group in [(h0,baselines),(ds,choices)]:
                assert data['task']=='swebench-pro/'+task and data['official_evaluation_performed']
                assert type(data['official_resolved'])==bool
                group.append(data['official_resolved'])
        write(v.ROOT/(role+'-history.json'),dict(h0=baselines,ds=choices,tasks=TASKS))
        print(role,sum(baselines),sum(choices))
if __name__=='__main__':
    main()
