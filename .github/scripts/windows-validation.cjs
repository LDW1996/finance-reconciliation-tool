// A fast build may reuse only a successful Windows check for this exact source.
module.exports = async ({github, context, core, sleep = ms => new Promise(resolve => setTimeout(resolve, ms))}) => {
  try {
    for (let attempt = 0; attempt <= 40; attempt++) {
      const {data} = await github.rest.actions.listWorkflowRuns({
        ...context.repo, workflow_id: 'windows-tests.yml',
        head_sha: context.sha, per_page: 100,
      });
      const runs = data.workflow_runs.filter(run =>
        run.head_sha === context.sha && ['push', 'workflow_dispatch'].includes(run.event));
      if (runs.some(run => run.conclusion === 'success')) {
        await core.summary.addRaw('快速打包：同一提交的 Windows Tests 和 EXE 快速检查均已通过。').write();
        return;
      }
      if (attempt === 40 || !runs.some(run => ['queued', 'in_progress', 'waiting', 'pending'].includes(run.status))) break;
      core.info('同一提交的 Windows Tests 仍在运行，15 秒后再次检查。');
      await sleep(15000);
    }
    core.setFailed('当前提交尚无通过的 Windows Tests 记录。请检查测试结果或取消快速打包运行完整流程。');
  } catch (error) {
    core.setFailed('无法核验 Windows 测试记录，未跳过验证。请取消“快速打包”运行完整流程，或稍后重试。');
  }
};
