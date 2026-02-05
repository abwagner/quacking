import React from 'react';
import { Typography } from '@mui/material';
import { useParams } from 'react-router-dom';

const Tasks = () => {
  const { projectId } = useParams();

  return (
    <div>
      <Typography variant="h4" component="h1" gutterBottom>
        Tasks
      </Typography>
      <Typography variant="body1">
        Tasks for project {projectId} will be displayed here.
      </Typography>
    </div>
  );
};

export default Tasks;
